"""Per-user configuration for an explicitly enrolled mobile browser."""

from dataclasses import asdict, dataclass, replace
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from time import time
import winreg

from mobile_view import BrowserRegistration, private_url


RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_NAME = 'Remote Core Mobile'


@dataclass(frozen=True)
class MobileStandby:
    origin: str
    display: str
    control: bool
    switching: bool
    high_quality: bool
    registration: BrowserRegistration | None = None


def config_path():
    return Path(os.environ['LOCALAPPDATA']) / 'Remote Core' / 'mobile-standby.json'


def load_standby():
    try:
        raw = config_path().read_text(encoding='utf-8')
    except FileNotFoundError:
        return None
    except UnicodeError as exc:
        raise OSError('スマホの登録情報を読み取れません。登録を解除してやり直してください。') from exc
    try:
        fields = json.loads(raw)
        registration = BrowserRegistration(**fields.pop('registration'))
        settings = MobileStandby(**fields, registration=registration)
        if (settings.origin != private_url(settings.origin) or not isinstance(settings.display, str)
                or any(type(value) is not bool for value in (settings.control, settings.switching, settings.high_quality))
                or not re.fullmatch(r'[0-9a-f]{64}', registration.digest)
                or not re.fullmatch(r'[!-~]{1,512}', registration.login)
                or type(registration.expires) is not int):
            raise ValueError
        return settings
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise OSError('スマホの登録情報を読み取れません。登録を解除してやり直してください。') from exc


def startup_command():
    executable = Path(sys.executable)
    args = ''
    if not getattr(sys, 'frozen', False):
        # Microsoft's Python installs pythonw next to python; don't open a console at sign-in.
        windowed = executable.with_name('pythonw.exe')
        if executable.name.lower() == 'python.exe' and windowed.is_file():
            executable = windowed
        script = Path(__file__).with_name('remote_core.py').resolve()
        args = f' "{script}"'
    command = f'"{executable}"{args} --mobile-standby'
    if len(command) > 260:
        raise OSError('起動ファイルの場所が長すぎます。短いパスのフォルダーに移動してください。')
    return command


def startup_diagnostic(settings, *, config_invalid=False, now=None):
    """Read only: check registration and the current user's next-sign-in entry."""
    if config_invalid:
        return '登録情報を読み取れません。登録を解除してやり直してください。'
    if settings is None or settings.registration is None:
        return '端末未登録のため無効です。'
    if settings.registration.expires <= (time() if now is None else now):
        return '端末の登録期限が切れました。登録し直してください。'
    try:
        expected = startup_command()
    except OSError:
        return '現在の配置では自動起動を登録できません。短いパスに配置してください。'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_QUERY_VALUE) as key:
            command, value_type = winreg.QueryValueEx(key, RUN_NAME)
    except FileNotFoundError:
        return '自動起動の設定がありません。登録をやり直してください。'
    except OSError:
        return 'Windowsの自動起動設定を読み取れませんでした。'
    if value_type != winreg.REG_SZ or command != expected:
        return '自動起動の設定が今の起動ファイルと一致しません。移動後は登録し直してください。'
    return '設定あり。Windowsへのサインイン後に起動します。'


def save_standby(settings, registration):
    command = startup_command()
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            json.dump(asdict(replace(settings, registration=registration)), output)
        # Startup without a valid registration is a no-op.
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, command)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def forget_standby():
    config_path().unlink(missing_ok=True)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_NAME)
    except FileNotFoundError:
        pass
