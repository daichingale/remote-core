"""Run an explicitly selected, pinned compatibility engine in laboratory use."""

import argparse
import ipaddress
import os
from pathlib import Path
import subprocess

from engine_artifact import verified_executable, verified_sciter, verified_ui

LAB_NETWORKS = tuple(map(ipaddress.ip_network, ('127.0.0.0/8', '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))


def direct_target(text):
    address, separator, port = text.strip().partition(':')
    address = ipaddress.IPv4Address(address)
    if not any(address in network for network in LAB_NETWORKS):
        raise ValueError('実験版の接続先はループバックまたはプライベートIPv4アドレスです。')
    if separator:
        if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise ValueError('ポート番号が不正です。')
        return f'{address}:{int(port)}'
    return str(address)


def build_command(manifest, address=None):
    executable = verified_executable(manifest)
    command = [str(executable)]
    if address is not None:
        command.extend(('--connect', direct_target(address)))
    return command


def parse_probe(output, executable):
    lines = output.splitlines()
    expected_profile = executable.parent / 'remote-core-lab' / 'config'
    if (len(lines) != 4 or lines[0] != 'REMOTE_CORE_LAB_INFO_V1' or lines[1] != 'RemoteCoreLab'
            or Path(lines[2]).resolve() != expected_profile.resolve()
            or lines[3] != r'\\.\pipe\RemoteCoreLab\query'):
        raise ValueError('互換エンジンの隔離設定を確認できませんでした。')
    return lines[1], lines[2]


def probe(executable):
    result = subprocess.run([str(executable), '--remote-core-lab-info'], cwd=executable.parent,
                            capture_output=True, encoding='utf-8', timeout=8, check=True,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return parse_probe(result.stdout, executable)


def launch_verified(manifest, address=None):
    command = build_command(manifest, address)
    executable = Path(command[0])
    verified_sciter(manifest)
    verified_ui(manifest)
    probe(executable)
    return subprocess.Popen(command, cwd=executable.parent, env=isolated_environment(executable))


def isolated_environment(executable):
    root = executable.parent.resolve(strict=True)
    custom = root / 'custom.txt'
    if custom.exists() or custom.is_symlink():
        raise ValueError('独自設定で隔離名が上書きされるため起動できません。')
    profile = root / 'remote-core-lab'
    profile.mkdir(exist_ok=True)
    if profile.resolve() != profile:
        raise ValueError('互換エンジンの保存先がバンドル外を指しています。')
    temporary = profile / 'temp'
    temporary.mkdir(exist_ok=True)
    if temporary.resolve() != temporary:
        raise ValueError('互換エンジンの一時フォルダーがバンドル外を指しています。')
    return {**os.environ, 'TEMP': str(temporary), 'TMP': str(temporary)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument('--verify', action='store_true')
    operation.add_argument('--probe', action='store_true')
    operation.add_argument('--host', action='store_true')
    operation.add_argument('--connect', metavar='IP[:PORT]')
    args = parser.parse_args()
    try:
        if args.verify:
            print(build_command(args.manifest)[0])
        elif args.probe:
            executable = Path(build_command(args.manifest)[0])
            verified_sciter(args.manifest)
            verified_ui(args.manifest)
            name, settings = probe(executable)
            print(f'{name}: {settings}')
        else:
            launch_verified(args.manifest, args.connect)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
