"""DataChannel-only PyAV stub used when packaging kuuki-pad.exe.

aiortc imports PyAV types at module import time even when only WebRTC
DataChannels are used. kuuki-pad never sends or receives audio/video, so
shipping the full PyAV + FFmpeg DLL stack (~29 MiB compressed) is dead weight.
This package satisfies aiortc's imports and raises loudly if a media codec path
is ever touched.

It is only placed on PyInstaller's module search path in
``packaging/kuuki-pad.spec``; source/test runs still use the real ``av`` wheel.
"""

__kuuki_av_stub__ = True


class _MediaDisabledCodec:
    @classmethod
    def create(cls, *args, **kwargs):
        raise RuntimeError(
            "kuuki-pad uses PeerJS DataChannel only; audio/video codecs are not bundled"
        )


class CodecContext(_MediaDisabledCodec):
    pass


class AudioCodecContext(_MediaDisabledCodec):
    pass


class VideoCodecContext(_MediaDisabledCodec):
    pass


class Frame:
    pass


class AudioFrame(Frame):
    pass


class VideoFrame(Frame):
    pass


class Packet:
    pass


class AudioResampler(_MediaDisabledCodec):
    pass


class FFmpegError(Exception):
    pass


class AudioStream:
    pass


class VideoStream:
    pass


class InputContainer:
    pass


class OutputContainer:
    pass


def open(*args, **kwargs):
    raise RuntimeError(
        "kuuki-pad uses PeerJS DataChannel only; PyAV media container is not bundled"
    )