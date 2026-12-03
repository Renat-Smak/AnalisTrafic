"""Счётчики активных интерфейсов этого компьютера из Windows IP Helper."""

import ctypes as ct
from functools import lru_cache


U32 = ct.c_uint32
U64 = ct.c_uint64
GUID = ct.c_ubyte * 16


class InterfaceRow(ct.Structure):
    # Порядок и выравнивание полей соответствуют MIB_IF_ROW2 из netioapi.h.
    _fields_ = [
        ("luid", U64), ("index", U32), ("guid", GUID),
        ("alias", ct.c_wchar * 257), ("description", ct.c_wchar * 257),
        ("address_length", U32), ("address", ct.c_ubyte * 32),
        ("permanent_address", ct.c_ubyte * 32),
        ("mtu", U32), ("type", U32), ("tunnel", U32), ("medium", U32),
        ("physical_medium", U32), ("access", U32), ("direction", U32),
        ("flags", ct.c_ubyte), ("status", U32), ("admin", U32),
        ("media_state", U32), ("network_guid", GUID), ("connection_type", U32),
    ] + [(name, U64) for name in (
        "tx_speed", "rx_speed", "in_bytes", "in_unicast", "in_other",
        "in_discards", "in_errors", "in_unknown", "in_unicast_bytes",
        "in_multicast_bytes", "in_broadcast_bytes", "out_bytes", "out_unicast",
        "out_other", "out_discards", "out_errors", "out_unicast_bytes",
        "out_multicast_bytes", "out_broadcast_bytes", "out_queue",
    )]


class InterfaceTable(ct.Structure):
    _fields_ = [("count", U32), ("rows", InterfaceRow * 1)]


@lru_cache(maxsize=1)
def ip_helper():
    dll = ct.WinDLL("iphlpapi")
    dll.GetIfTable2.argtypes = [ct.POINTER(ct.POINTER(InterfaceTable))]
    dll.GetIfTable2.restype = U32
    dll.FreeMibTable.argtypes = [ct.c_void_p]
    dll.FreeMibTable.restype = None
    return dll


def read_adapters():
    api = ip_helper()
    table = ct.POINTER(InterfaceTable)()
    status = api.GetIfTable2(ct.byref(table))
    if status:
        raise ct.WinError(status)
    try:
        header = table.contents
        rows = (InterfaceRow * header.count).from_address(ct.addressof(header) + InterfaceTable.rows.offset)
        adapters = {}
        for row in rows:
            # OperStatusUp = 1, IF_TYPE_SOFTWARE_LOOPBACK = 24, бит 1 — фильтр.
            if row.status != 1 or row.type == 24 or row.flags & 2:
                continue
            counters = (row.in_bytes, row.out_bytes, row.in_unicast + row.in_other,
                        row.out_unicast + row.out_other)
            adapters[row.luid] = (row.alias, counters)
        return adapters
    finally:
        api.FreeMibTable(table)
