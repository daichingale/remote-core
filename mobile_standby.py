"""Per-user configuration for an explicitly enrolled mobile browser."""

from dataclasses import asdict, dataclass, replace
import json
import os
from pathlib import Path
import re
import sys
import tempfile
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
