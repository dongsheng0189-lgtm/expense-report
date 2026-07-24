import ipaddress


def ip_allowed(client_ip, allowed):
    try:
        ip = ipaddress.ip_address((client_ip or "").strip())
    except ValueError:
        return False
    for item in allowed or []:
        item = str(item).strip()
        if not item:
            continue
        try:
            if "/" in item:
                if ip in ipaddress.ip_network(item, strict=False):
                    return True
            elif ip == ipaddress.ip_address(item):
                return True
        except ValueError:
            continue
    return False


def location_ok_for(user, client_ip):
    if user is None:
        return False
    if user.role in ("accountant", "super_admin"):
        return True
    store = getattr(user, "store", None)
    if store is None:
        return False
    return ip_allowed(client_ip, store.get_allowed_ips())
