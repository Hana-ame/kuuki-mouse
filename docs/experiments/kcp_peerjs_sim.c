/*
 * KCP-over-PeerJS-like-channel feasibility probe.
 * Build:
 *   curl -L -o ikcp.c https://fastly.jsdelivr.net/gh/skywind3000/kcp@master/ikcp.c
 *   curl -L -o ikcp.h https://fastly.jsdelivr.net/gh/skywind3000/kcp@master/ikcp.h
 *   gcc -O2 -o kcp_sim kcp_peerjs_sim.c ikcp.c
 *
 * Emulates a 192,457-byte screenshot response carried by KCP segments, each
 * wrapped in the PeerJS JSON/base64 frame shape:
 *   {"v":1,"k":"kcp","d":"<base64(KCP segment)>"}   // 25 B envelope
 * Modes:
 *   unreliable  - unordered, random frame loss (UDP-like DataChannel)
 *   reliable    - reliable ordered with loss causing a 200 ms SCTP-like stall
 *                 that blocks all later frames in the same direction
 *   clean       - no loss, fixed 20 ms one-way delay
 * KCP: mtu=1200, wnd=128, fast mode nodelay(1,10,2,1), update every 1 ms tick.
 */
#include "ikcp.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#define PAYLOAD_LEN 192457
#define MTU 1200
#define WND 128
#define BASE_DELAY 20
#define JITTER 10
#define SCTP_STALL 200
#define TIMEOUT_MS 15000
#define MAX_PKTS 40000
#define MAX_FRAME 16384

enum { MODE_UNRELIABLE = 0, MODE_RELIABLE = 1, MODE_CLEAN = 2 };

typedef struct Pkt {
    uint32_t due;
    int dir;          /* 0: A->B, 1: B->A */
    int len;
    unsigned char *data;
} Pkt;

typedef struct Sim Sim;

typedef struct End {
    Sim *sim;
    int dir;
} End;

struct Sim {
    uint32_t now;
    uint32_t rng;
    int mode;
    double loss;
    uint32_t last_due[2];
    Pkt q[MAX_PKTS];
    int qn;

    long tx_frames[2];
    long tx_bytes[2];
    long push_frames[2];
    long retrans_pushes;
    long acks;
    long drops;
    long stalls;
    long max_frame;

    /* seen (sn, frg) for sender push segments */
    uint64_t seen[8192];
    int seen_n;

    ikcpcb *a;
    ikcpcb *b;
};

static uint32_t rnd32(Sim *s) {
    uint32_t x = s->rng;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    s->rng = x;
    return x;
}

static double rand01(Sim *s) {
    return (double)(rnd32(s) % 1000000u) / 1000000.0;
}

static uint32_t rd32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void enqueue(Sim *s, Pkt p) {
    if (s->qn >= MAX_PKTS) {
        fprintf(stderr, "packet queue overflow\n");
        exit(2);
    }
    int i = s->qn++;
    while (i > 0 && s->q[i - 1].due > p.due) {
        s->q[i] = s->q[i - 1];
        i--;
    }
    s->q[i] = p;
}

static int on_output(const char *buf, int len, ikcpcb *kcp, void *user) {
    (void)kcp;
    End *e = (End *)user;
    Sim *s = e->sim;
    int dir = e->dir;

    unsigned char cmd = (unsigned char)buf[4];
    unsigned char frg = (unsigned char)buf[5];
    uint32_t sn = rd32((const unsigned char *)buf + 12);

    /* 25-byte JSON envelope + standard base64 expansion */
    long frame = 25 + 4 * ((len + 2) / 3);
    s->tx_frames[dir]++;
    s->tx_bytes[dir] += frame;
    if (frame > s->max_frame) s->max_frame = frame;
    if (frame > MAX_FRAME) {
        fprintf(stderr, "frame exceeds %d: %ld\n", MAX_FRAME, frame);
        exit(3);
    }

    /* KCP cmd values (defined in ikcp.c, not ikcp.h): 81=PUSH, 82=ACK */
    if (cmd == 81) {
        s->push_frames[dir]++;
        if (dir == 0) {
            uint64_t key = ((uint64_t)sn << 8) | frg;
            int dup = 0;
            for (int i = 0; i < s->seen_n; i++) {
                if (s->seen[i] == key) { dup = 1; break; }
            }
            if (dup) {
                s->retrans_pushes++;
            } else if (s->seen_n < (int)(sizeof(s->seen)/sizeof(s->seen[0]))) {
                s->seen[s->seen_n++] = key;
            }
        }
    } else if (cmd == 82) {
        s->acks++;
    }

    uint32_t due;
    if (s->mode == MODE_UNRELIABLE) {
        if (rand01(s) < s->loss) {
            s->drops++;
            return 0;
        }
        due = s->now + BASE_DELAY + (uint32_t)(rnd32(s) % (JITTER + 1));
    } else if (s->mode == MODE_RELIABLE) {
        uint32_t extra = 0;
        if (rand01(s) < s->loss) {
            s->stalls++;
            extra = SCTP_STALL;
        }
        due = s->now + BASE_DELAY + extra +
              (uint32_t)(rnd32(s) % (JITTER + 1));
        if (due < s->last_due[dir]) due = s->last_due[dir];
        s->last_due[dir] = due;
    } else {
        due = s->now + BASE_DELAY;
    }

    Pkt p;
    p.due = due;
    p.dir = dir;
    p.len = len;
    p.data = (unsigned char *)malloc((size_t)len);
    if (!p.data) exit(4);
    memcpy(p.data, buf, (size_t)len);
    enqueue(s, p);
    return 0;
}

static uint32_t fnv1a(const unsigned char *p, int n) {
    uint32_t h = 2166136261u;
    for (int i = 0; i < n; i++) {
        h ^= p[i];
        h *= 16777619u;
    }
    return h;
}

static void run_one(int mode, double loss, uint32_t seed, int run_idx) {
    Sim s;
    memset(&s, 0, sizeof(s));
    s.rng = seed * 2654435761u + 1u;
    if (s.rng == 0) s.rng = 1;
    s.mode = mode;
    s.loss = loss;

    End ea, eb;
    ea.sim = &s; ea.dir = 0;
    eb.sim = &s; eb.dir = 1;
    s.a = ikcp_create(0x12345678u, &ea);
    s.b = ikcp_create(0x12345678u, &eb);
    ikcp_setmtu(s.a, MTU);
    ikcp_setmtu(s.b, MTU);
    ikcp_wndsize(s.a, WND, WND);
    ikcp_wndsize(s.b, WND, WND);
    /* byte-stream mode: one ikcp_send of 192 KB exceeds message-mode's
       127-fragment (IKCP_WND_RCV=128) single-message cap. */
    s.a->stream = 1;
    s.b->stream = 1;
    ikcp_nodelay(s.a, 1, 10, 2, 1);
    ikcp_nodelay(s.b, 1, 10, 2, 1);
    s.a->output = on_output;
    s.b->output = on_output;

    unsigned char *payload = (unsigned char *)malloc(PAYLOAD_LEN);
    if (!payload) exit(5);
    for (int i = 0; i < PAYLOAD_LEN; i++) payload[i] = (unsigned char)((i * 31 + 7) & 0xff);
    uint32_t want_hash = fnv1a(payload, PAYLOAD_LEN);

    unsigned char *recvbuf = (unsigned char *)malloc(PAYLOAD_LEN + 1024);
    if (!recvbuf) exit(6);

    /* ikcp_send also rejects a single call with >=127 fragments even in
       stream mode; feed it 64 KiB slices and keep the byte stream. */
    int send_ret = 0;
    size_t off = 0;
    while (off < PAYLOAD_LEN) {
        int chunk = (int)((PAYLOAD_LEN - off) > 65536 ? 65536 : (PAYLOAD_LEN - off));
        int r = ikcp_send(s.a, (const char *)payload + off, chunk);
        if (r < 0) { send_ret = r; break; }
        off += (size_t)r;
    }
    int recv_len = 0;
    uint32_t got_hash = 0;
    int done = 0;

    for (s.now = 0; s.now < TIMEOUT_MS; s.now++) {
        ikcp_update(s.a, s.now);
        ikcp_update(s.b, s.now);

        while (s.qn > 0 && s.q[0].due <= s.now) {
            Pkt p = s.q[0];
            memmove(&s.q[0], &s.q[1], (size_t)(s.qn - 1) * sizeof(Pkt));
            s.qn--;
            ikcpcb *dst = (p.dir == 0) ? s.b : s.a;
            ikcp_input(dst, (const char *)p.data, p.len);
            free(p.data);
        }

        /* flush ACKs promptly after input */
        ikcp_update(s.a, s.now);
        ikcp_update(s.b, s.now);

        int cap = (PAYLOAD_LEN + 1024) - recv_len;
        if (cap > 0) {
            int n = ikcp_recv(s.b, (char *)recvbuf + recv_len, cap);
            if (n > 0) recv_len += n;
        }
        if (recv_len >= PAYLOAD_LEN) {
            got_hash = fnv1a(recvbuf, PAYLOAD_LEN);
            done = 1;
            break;
        }
    }

    int ok = done && recv_len == PAYLOAD_LEN && got_hash == want_hash && send_ret == 0;
    const char *mname = (mode == MODE_UNRELIABLE) ? "unreliable" :
                        (mode == MODE_RELIABLE) ? "reliable" : "clean";
    printf("%s,%.3f,%u,%d,%u,%d,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld\n",
           mname, loss, seed, run_idx, (unsigned)ok,
           send_ret, (long)(done ? (int)s.now : -1),
           s.push_frames[0], s.retrans_pushes,
           s.tx_bytes[0] + s.tx_bytes[1],
           s.tx_frames[0] + s.tx_frames[1],
           s.acks, s.drops, s.stalls, s.max_frame);

    free(recvbuf);
    free(payload);
    ikcp_release(s.a);
    ikcp_release(s.b);
    (void)run_idx;
}

int main(void) {
    printf("mode,loss,seed,run,ok,send_ret,elapsed_ms,push_frames,retrans_pushes,wire_bytes,total_frames,acks,drops,stalls,max_frame\n");
    double losses[] = {0.0, 0.03, 0.10, 0.20};
    for (int li = 0; li < 4; li++) {
        for (int run = 0; run < 5; run++) {
            run_one(MODE_UNRELIABLE, losses[li], (uint32_t)(run + 1), run);
        }
    }
    for (int run = 0; run < 5; run++) {
        run_one(MODE_RELIABLE, 0.03, (uint32_t)(run + 1), run);
    }
    for (int run = 0; run < 5; run++) {
        run_one(MODE_CLEAN, 0.0, (uint32_t)(run + 1), run);
    }
    return 0;
}