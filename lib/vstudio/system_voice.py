"""Installed macOS speech voices, exported locally through the system's say tool."""
import os
import platform
import re
import subprocess

SAY = '/usr/bin/say'


def voices():
    """Only voices exposed by this Mac; never download or change system speech settings."""
    if platform.system() != 'Darwin' or not os.path.isfile(SAY):
        return []
    r = subprocess.run([SAY, '-v', '?'], capture_output=True, text=True, timeout=15, check=True)
    out = []
    for line in r.stdout.splitlines():
        m = re.match(r'^(.+?)\s+([a-z]{2,3}[_-][A-Za-z0-9_-]+)\s+#', line)
        if m:
            name, lang = m.groups()
            out.append(dict(id=name.strip(), name=name.strip(), lang=lang.replace('_', '-')))
    return list({v["id"]: v for v in out}.values())


def narration_voices():
    """Only languages available for system narration in desk settings."""
    return sorted([v for v in voices() if v['lang'].startswith(('zh-', 'yue-', 'en-'))],
                  key=lambda v: ('Premium' not in v['name'], v['lang'] not in ('zh-CN', 'en-US'),
                                 not v['name'].startswith(('Samantha', 'Tingting')), v['name']))


def chinese_voices():
    return [v for v in narration_voices() if not v['lang'].startswith('en-')]


def voice_for(language, preferred=None):
    """Choose an installed voice in the requested language, never another language."""
    locale = language.replace('_', '-').lower()
    candidates = [v for v in voices() if v['lang'].lower().split('-')[0] == locale.split('-')[0]]
    if not candidates:
        raise RuntimeError(f'No installed macOS voice for {language}. Install a matching voice in System Settings.')
    return min(candidates, key=lambda v: (v['id'] != preferred,
               v['lang'].lower() != locale, 'Premium' not in v['name'], v['name']))['id']


def synth(text, voice, dst, tmp):
    if voice not in {v['id'] for v in voices()}:
        raise RuntimeError('The selected macOS voice is not installed. Choose an installed voice in Settings > Voice.')
    source = os.path.join(tmp, 'speech.txt')
    with open(source, 'w', encoding='utf-8') as f:
        f.write(text)
    # File input keeps punctuation, leading dashes and multiline user text out of command options.
    r = subprocess.run([SAY, '-v', voice, '-f', source, '-o', dst, '--file-format=AIFF'],
                       capture_output=True, text=True, timeout=max(60, min(900, len(text) * 0.5)))
    if r.returncode or not os.path.isfile(dst) or os.path.getsize(dst) < 128:
        raise RuntimeError('macOS could not export this voice. Choose another installed voice in Settings > Voice.')
