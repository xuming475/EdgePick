"""仅处理 Cloudflare 边缘地址；预览和实际测量使用同一套规则。"""

import re
from ipaddress import ip_network

# 离线范围，维护时请对照 https://www.cloudflare.com/ips/ 。不要直接展开整份清单。
EDGE_NETWORKS = tuple(ip_network(cidr) for cidr in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
    "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
    "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32",
    "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
))
DEFAULT_CIDRS = ("104.16.0.0/28", "104.17.0.0/28", "172.64.0.0/28")
MAX_ADDRESSES = 512
MAX_INPUT = 32_768
AddressInput = str | list[str] | None


def source_text(ips: AddressInput = None, cidrs: AddressInput = None) -> str:
    """把输入整理为可回填到文本框的格式，只在两个参数都省略时使用默认值。"""
    if ips is None and cidrs is None:
        cidrs = list(DEFAULT_CIDRS)
    parts = []
    for value in (ips, cidrs):
        if value is not None:
            parts.extend([value] if isinstance(value, str) else value)
    return "\n".join(parts)


def expand_ips(ips: AddressInput = None, cidrs: AddressInput = None) -> list[str]:
    """按首次出现顺序返回去重、规范化的数字地址。"""
    text = source_text(ips, cidrs)
    if len(text) > MAX_INPUT:
        raise ValueError(f"输入过长，最多 {MAX_INPUT} 个字符")

    seen = set()
    result: dict[str, None] = {}
    for token in re.split(r"[\s,，;；]+", text.strip()):
        if not token:
            continue
        try:
            # 不接受作用域 ID、URL、主机名，也不对输入做 DNS 解析。
            if "%" in token or len(token) > 64:
                raise ValueError
            net = ip_network(token, strict=False)
        except ValueError:
            raise ValueError(f"无效的 IP 或 CIDR：{token[:64]}") from None
        if net in seen:
            continue
        seen.add(net)
        if not any(net.version == edge.version and net.subnet_of(edge) for edge in EDGE_NETWORKS):
            raise ValueError(f"不在内置 Cloudflare 范围内：{token}")
        # 先检查地址数量，绝不能先把 IPv6 大段转成列表。
        if net.num_addresses > MAX_ADDRESSES:
            raise ValueError(f"{token} 过大，请缩小到 {MAX_ADDRESSES} 个地址以内")
        # 这里的前缀只是候选地址的分组，不是局域网子网，首尾地址也计入。
        for address in net:
            result[str(address)] = None
            if len(result) > MAX_ADDRESSES:
                raise ValueError(f"去重后最多允许 {MAX_ADDRESSES} 个地址")
    if not result:
        raise ValueError("请输入至少一个 Cloudflare IP 或 CIDR 网段")
    return list(result)
