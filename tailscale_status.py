"""Read the local Tailscale Serve configuration without modifying it."""

import json
import os
from pathlib import Path
import subprocess

from mobile_view import PORT, private_url


def serve_urls(config):
    urls = []
    for address, site in (config.get('Web') or {}).items():
        host, separator, port = address.rpartition(':')
        if not separator or port not in ('443', '8443'):
            continue
        if (config.get('AllowFunnel') or {}).get(address):
            continue
        if not (config.get('TCP') or {}).get(port, {}).get('HTTPS'):
            continue
        proxy = (site.get('Handlers') or {}).get('/', {}).get('Proxy', '')
        if proxy.rstrip('/') != f'http://127.0.0.1:{PORT}':
            continue
        try:
            urls.append(private_url(f'https://{host}' if port == '443' else f'https://{address}'))
        except ValueError:
            continue
    return sorted(set(urls))


def check_serve():
    program_files = os.environ.get('ProgramFiles')
    executable = Path(program_files or r'C:\Program Files') / 'Tailscale' / 'tailscale.exe'
    try:
        status = subprocess.run([str(executable), 'serve', 'status', '--json'], capture_output=True,
                                check=False, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
    except FileNotFoundError:
        return [], 'Tailscaleが見つかりません。WindowsでTailscaleを起動して接続してください。'
    except (OSError, subprocess.TimeoutExpired):
        return [], 'Tailscaleの状態を取得できません。Tailscaleが接続済みか確認してください。'
    if status.returncode != 0:
        return [], 'Tailscaleが応答しないか、状態の取得が許可されていません。WindowsでTailscaleの接続を確認してください。'
    try:
        urls = serve_urls(json.loads(status.stdout or b'{}') or {})
    except (AttributeError, ValueError, TypeError):
        return [], 'Serveの設定を読み取れません。PowerShellで tailscale serve status を確認してください。'
    if not urls:
        return [], 'Remote Core用の非公開HTTPS転送が見つかりません。PowerShellで tailscale serve status を確認してください。'
    return urls, 'このPCのServe転送を確認しました。スマホからの到達性は、スマホのTailscaleを接続して確認してください。'
