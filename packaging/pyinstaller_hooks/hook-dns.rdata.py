"""Override hooks-contrib ``hook-dns.rdata.py`` for kuuki-pad.

The stock hook collects every dnspython record-type module (~100 files, most of
them unused). aioice's mDNS helper only publishes/resolves A/AAAA using
``dns.rdata.GenericRdata``; dnspython's ``get_rdata_class`` catches ImportError
for any missing ``dns.rdtypes.*`` module and falls back to GenericRdata, which is
exactly what aioice expects (it calls ``item.to_generic()``).
"""

hiddenimports = []