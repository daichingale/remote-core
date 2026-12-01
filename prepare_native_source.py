"""Prepare a pinned upstream source copy for a local-only compatibility build."""

import argparse
from pathlib import Path
import subprocess

UPSTREAM = '6c578292e8ebbbec708b76986ba8c4bc7c509747'
COMMON = '7e1c392c62d39c364127307cd408421dd5f8cfb0'
IDENTITY = 'RemoteCoreLab'
EDITS = (
    ('RwLock::new("RustDesk".to_owned());', f'RwLock::new("{IDENTITY}".to_owned());'),
    ('pub const RENDEZVOUS_SERVERS: &[&str] = &["rs-ny.rustdesk.com"];',
     'pub const RENDEZVOUS_SERVERS: &[&str] = &["127.0.0.1"];'),
    ('    pub fn path<P: AsRef<Path>>(p: P) -> PathBuf {',
     '''    pub fn path<P: AsRef<Path>>(p: P) -> PathBuf {
        #[cfg(windows)]
        {
            let exe = std::env::current_exe().expect("lab engine path");
            return exe.parent().expect("lab engine folder").join("remote-core-lab").join("config").join(p);
        }'''),
)
MAIN_START = '    if let Some(args) = crate::core_main::core_main().as_mut() {'
MAIN_DIAGNOSTICS = '''    #[cfg(windows)]
    if std::env::args().nth(1).as_deref() == Some("--remote-core-lab-info") {
        use hbb_common::config::{Config, APP_NAME};
        println!("REMOTE_CORE_LAB_INFO_V1");
        println!("{}", APP_NAME.read().unwrap());
        println!("{}", Config::path("").display());
        println!("{}", Config::ipc_path(""));
        return;
    }
'''


def git(directory, *args):
    return subprocess.check_output(['git', '-C', str(directory), *args], text=True).strip()


def isolate(text):
    for original, replacement in EDITS:
        if text.count(replacement) == 1 and original not in text.replace(replacement, '', 1):
            continue
        if text.count(original) == 1 and replacement not in text:
            text = text.replace(original, replacement, 1)
        else:
            raise ValueError('The source does not match the pinned compatibility baseline.')
    return text


def prepare(source):
    common = source / 'libs' / 'hbb_common'
    if git(source, 'rev-parse', 'HEAD') != UPSTREAM or git(common, 'rev-parse', 'HEAD') != COMMON:
        raise ValueError('The source or its submodule revision differs from the pinned baseline.')
    relative = 'src/config.rs'
    target = common / relative
    changes = git(common, 'status', '--short')
    if changes not in ('', 'M src/config.rs') or target.is_symlink():
        raise ValueError('The working copy has unexpected changes.')
    pristine = git(common, 'show', f'HEAD:{relative}') + '\n'
    isolated = isolate(pristine)
    current = target.read_text(encoding='utf-8')
    previous = pristine.replace(*EDITS[0]).replace(*EDITS[1])
    if current not in (pristine, previous, isolated):
        raise ValueError('The config file has local edits outside the isolation changes.')
    if current != isolated:
        target.write_text(isolated, encoding='utf-8', newline='\n')
    relative_main = 'src/main.rs'
    main_file = source / relative_main
    main = git(source, 'show', f'HEAD:{relative_main}') + '\n'
    if main.count(MAIN_START) != 1 or main_file.is_symlink():
        raise ValueError('The native entry point differs from the pinned baseline.')
    probed = main.replace(MAIN_START, MAIN_DIAGNOSTICS + MAIN_START, 1)
    present = main_file.read_text(encoding='utf-8')
    if present not in (main, probed):
        raise ValueError('The native entry point contains unexpected edits.')
    if present != probed:
        main_file.write_text(probed, encoding='utf-8', newline='\n')
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('working_copy', type=Path)
    options = parser.parse_args()
    print(prepare(options.working_copy.resolve(strict=True)))


if __name__ == '__main__':
    main()
