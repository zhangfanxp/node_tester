# /// script
# dependencies = [
#   "requests",
#   "rich",
#   "PyYAML",
# ]
# ///

import base64
import socket
import time
import requests
import re
import json
import yaml
from urllib.parse import urlparse, unquote
from rich.console import Console
from rich.table import Table
from concurrent.futures import ThreadPoolExecutor

def decode_base64(data):
    """尝试解码 Base64 数据 (支持标准和 URL 安全格式)"""
    try:
        data = data.strip()
        data = data.replace('-', '+').replace('_', '/')
        missing_padding = len(data) % 4
        if missing_padding:
            data += '=' * (4 - missing_padding)
        return base64.b64decode(data).decode('utf-8', errors='ignore')
    except Exception:
        return data

def parse_nodes(content):
    """从内容中提取所有代理节点信息"""
    nodes = []
    
    # 1. 尝试作为 YAML 解析 (Clash 格式)
    try:
        data = yaml.safe_load(content)
        if isinstance(data, dict) and 'proxies' in data:
            for p in data['proxies']:
                if isinstance(p, dict) and 'server' in p and 'port' in p:
                    # 将 YAML 节点转换为简单的 dict 格式供后续使用
                    nodes.append({
                        "name": p.get('name', 'Clash节点'),
                        "host": p.get('server'),
                        "port": int(p.get('port', 443))
                    })
            if nodes: return nodes
    except:
        pass

    # 2. 尝试作为整段 Base64 解码 (V2Ray 格式)
    decoded_content = decode_base64(content)
    
    # 3. 查找所有类似 protocol://... 的链接
    pattern = r'[a-zA-Z0-9]+://[^\s,]+'
    uris = []
    uris.extend(re.findall(pattern, content))
    uris.extend(re.findall(pattern, decoded_content))
    
    valid_protocols = ('vless://', 'vmess://', 'ss://', 'trojan://', 'ssr://', 'hysteria://', 'hysteria2://', 'tuic://')
    for uri in set(uris):
        if uri.startswith(valid_protocols):
            info = get_node_info_from_uri(uri)
            if info: nodes.append(info)
    
    return nodes

def get_node_info_from_uri(uri):
    """从 URI 字符串提取节点信息"""
    try:
        if uri.startswith('vmess://'):
            try:
                vmess_data = decode_base64(uri[8:])
                data = json.loads(vmess_data)
                return {"name": data.get('ps', 'vmess节点'), "host": data.get('add'), "port": int(data.get('port', 443))}
            except: pass

        parsed = urlparse(uri)
        name = unquote(parsed.fragment) if parsed.fragment else "未知节点"
        netloc = parsed.netloc
        if '@' in netloc:
            _, address = netloc.split('@', 1)
        else:
            address = netloc
        
        if ':' in address:
            host, port_str = address.rsplit(':', 1)
            port = int(port_str)
        else:
            host = address
            port = 443
        return {"name": name, "host": host, "port": port}
    except:
        return None

def test_latency(node):
    """测试 TCP 连接延迟"""
    if not node or not node.get('host'):
        return "解析失败", float('inf')
    
    host = node['host']
    port = node['port']
    start_time = time.time()
    try:
        with socket.create_connection((host, port), timeout=3):
            latency = (time.time() - start_time) * 1000
            return f"{latency:.2f} ms", latency
    except:
        return "连接失败", float('inf')

def process_node(node_info):
    """处理单个节点对象"""
    status, latency_val = test_latency(node_info)
    return {
        "name": node_info.get('name', '未知'),
        "host": node_info.get('host', 'N/A'),
        "status": status,
        "latency": latency_val
    }

def main():
    console = Console()
    console.print("[bold green]=== 科学上网节点测速工具 v3.0 (支持 Clash) ===[/bold green]")
    
    console.print("\n[dim]支持输入：\n1. Clash 订阅链接 (target=clash)\n2. 普通订阅链接 (V2Ray/SS)\n3. 节点链接 (vless://, vmess:// 等)\n4. 混合粘贴[/dim]")
    user_input = console.input("\n[bold cyan]请输入内容:[/bold cyan]\n")
    
    parts = [p.strip() for p in re.split(r'[,\s\n]+', user_input) if p.strip()]
    if not parts:
        console.print("[red]错误: 未检测到输入。[/red]")
        return

    all_node_objects = []
    sub_urls = []
    direct_uris = []

    for p in parts:
        if p.startswith(('http://', 'https://')):
            sub_urls.append(p)
        elif '://' in p:
            direct_uris.append(p)

    # 处理直接输入的节点链接
    for uri in direct_uris:
        info = get_node_info_from_uri(uri)
        if info: all_node_objects.append(info)

    # 获取订阅内容
    if sub_urls:
        console.print("\n[bold blue]正在获取订阅内容...[/bold blue]")
        for sub in sub_urls:
            try:
                headers = {'User-Agent': 'ClashforWindows/0.20.39'}
                resp = requests.get(sub, timeout=15, headers=headers)
                resp.raise_for_status()
                
                nodes = parse_nodes(resp.text)
                all_node_objects.extend(nodes)
                console.print(f"成功从 [dim]{sub[:30]}...[/dim] 提取到 [green]{len(nodes)}[/green] 个节点")
            except Exception as e:
                console.print(f"[red]获取失败 {sub}: {str(e)}[/red]")

    # 去重 (按 host 和 port)
    seen = set()
    unique_nodes = []
    for n in all_node_objects:
        identifier = f"{n['host']}:{n['port']}"
        if identifier not in seen:
            seen.add(identifier)
            unique_nodes.append(n)

    if not unique_nodes:
        console.print("\n[red]未能识别到任何有效节点！[/red]")
        return

    console.print(f"\n[bold blue]开始并发测速 ([white]{len(unique_nodes)}[/white] 个节点)...[/bold blue]\n")
    
    with ThreadPoolExecutor(max_workers=50) as executor:
        results = list(executor.map(process_node, unique_nodes))
    
    results.sort(key=lambda x: x['latency'])
    
    table = Table(title="测速结果 (按延迟排序)")
    table.add_column("节点名称", style="cyan", no_wrap=True)
    table.add_column("地址", style="magenta")
    table.add_column("延迟", justify="right")
    
    for res in results:
        if res['latency'] < 200:
            style = "green"
        elif res['latency'] < 500:
            style = "yellow"
        elif res['latency'] < 2000:
            style = "orange3"
        else:
            style = "red"
        table.add_row(res['name'], res['host'], res['status'], style=style)
    
    console.print(table)
    console.print(f"\n[bold green]测试完成！[/bold green] (共 {len(results)} 个节点)")

if __name__ == "__main__":
    main()
