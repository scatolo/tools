#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
.SYNOPSIS
    Squeeze - riduzione di video (HEVC), foto (JPEG) e audio (Opus / M4A / AAC / MP3) con verifica qualita'.

.DESCRIPTION
    TUI testuale centrata per:
      * scegliere una cartella di video (cambia a ogni sessione, l'ultima viene ricordata)
      * comprimere con NVIDIA NVENC (hevc_nvenc), Intel Quick Sync (hevc_qsv) o x265 (software)
      * verificare la qualita' di ogni file con VMAF contro l'originale
      * ricodificare automaticamente a qualita' piu' alta i file sotto soglia
      * salvare un log CSV con dimensioni, risparmio e punteggio di ogni file
      * gestire sia clip DJI sia Sony Alpha (audio PCM -> AAC per compatibilita' social,
        copia dei file XML/SRT affiancati, conversione 4:2:2 -> 4:2:0 quando serve)
      * comprimere le foto JPEG (Sony Alpha, ecc.) con ImageMagick, verificando SSIM e metadati
      * convertire e aggregare librerie audio (FLAC, WAV, MP3, AIFF, M4A, AAC, OGG, WMA, APE, ALAC, Opus)
        con focus principale su Opus (riscrittura nativa pagina Ogg OpusTags, artisti multipli come tag ARTIST
        separati) e opzione per M4A (AAC), AAC (.aac) o MP3 (libmp3lame), modalita' mirror o aggregata
        Artista/Album (Various Artists, Disc N) e salvataggio copertina (cover.jpeg / originale)

    Gli originali non vengono mai modificati; possono essere eliminati su richiesta dopo conversione riuscita (DeleteOriginals).
    Requisiti: Linux (Fedora), python3, ffmpeg e ffprobe nel PATH (build "full" con libvmaf
    e libopus); per le foto ImageMagick 7 (comando "magick"). exiftool e' opzionale (verifica metadati piu' precisa).
"""
import base64
import csv
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

try:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

# --- ANSI Colors ---
CYAN = '\033[36m'
GREEN = '\033[32m'
YELLOW = '\033[33m'
RED = '\033[31m'
GRAY = '\033[90m'
RESET = '\033[0m'

def print_color(text, color=RESET, end='\n'):
    print(f"{color}{text}{RESET}", end=end)

def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')

script_dir = Path(__file__).resolve().parent
config_path = script_dir / 'squeeze.config.json'
legacy_config_path = script_dir / 'dji-compress.config.json'

# ----------------------------------------------------------------------------
#  CONFIGURAZIONE (salvata in squeeze.config.json accanto allo script)
# ----------------------------------------------------------------------------
cfg = {
    'SourceDir': '',
    'OutDir': '',
    'Recurse': False,
    'Encoder': 'auto',
    'NvencCq': 24,
    'NvencPreset': 'p7',
    'QsvQuality': 24,
    'X265Crf': 20,
    'X265Preset': 'medium',
    'VmafThreshold': 96,
    'VmafSubsample': 5,
    'VmafAuto4k': True,
    'VmafFastSample': True,
    'AutoRetry': True,
    'MaxRetries': 2,
    'Overwrite': False,
    'DeleteOriginals': False,
    'PreserveDates': True,
    'Force10Bit': True,
    'AudioMode': 'auto',
    'AacBitrate': 320,
    'NormalizeXvYCC': True,
    'CopySidecars': True,
    'SidecarExts': ['.xml', '.srt', '.xmp'],
    'PhotoQuality': 90,
    'PhotoSsim': 0.990,
    'PhotoProgressive': True,
    'PhotoVerify': True,
    'PhotoExtensions': ['.jpg', '.jpeg'],
    'Extensions': ['.mp4', '.mov'],
    'LutEnabled': False,
    'LutPath': '',
    'LutInterp': 'tetrahedral',
    'MasterNvencCq': 16,
    'MasterQsvQuality': 16,
    'MasterX265Crf': 14,
    'MasterVerify': True,
    'AudioFormat': 'opus',
    'AudioLayout': 'mirror',
    'AudioOutDir': '',
    'AudioFallbackArtist': 'Unknown',
    'AudioFallbackAlbum': 'Unknown',
    'OpusBitrate': 160,
    'OpusCover': True,
    'OpusExtensions': ['.wav', '.flac', '.mp3', '.aiff', '.aif', '.m4a', '.aac', '.ogg', '.oga', '.wma', '.ape', '.alac', '.opus'],
    'OpusCoverNames': ['cover', 'folder', 'front', 'album', 'albumart', 'albumcover'],
    'OpusCoverExts': ['.jpg', '.jpeg', '.png'],
    'RenameHead': '',
    'RenameTail': '',
    'RenameDayCutoffHour': 0,
    'YtUploaderPath': '',
    'YtSecretsPath': '',
    'YtTokenPath': '',
    'YtPrivacy': 'private',
    'YtTitleTemplate': '{nome}',
    'YtDescription': '{nome}',
    'YtPlaylistId': '',
    'YtRateLimitKbps': 0,
    'YtDelaySec': 5,
    'YtNotify': False,
    'YtSourceMode': 'auto'
}

def import_config():
    path = config_path
    if not path.exists():
        if legacy_config_path.exists():
            path = legacy_config_path
        else:
            return
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            loaded = json.load(f)
        for k, v in loaded.items():
            if k in cfg:
                cfg[k] = v
        # Auto-migrazione estensioni/cover audio da vecchi config solo WAV/FLAC
        if isinstance(cfg.get('OpusExtensions'), list) and len(cfg['OpusExtensions']) == 2:
            low_exts = [str(e).lower() for e in cfg['OpusExtensions']]
            if '.wav' in low_exts and '.flac' in low_exts:
                cfg['OpusExtensions'] = ['.wav', '.flac', '.mp3', '.aiff', '.aif', '.m4a', '.aac', '.ogg', '.oga', '.wma', '.ape', '.alac', '.opus']
        if isinstance(cfg.get('OpusCoverNames'), list) and len(cfg['OpusCoverNames']) == 4:
            cfg['OpusCoverNames'] = ['cover', 'folder', 'front', 'album', 'albumart', 'albumcover']
        if cfg.get('AudioFormat') not in ('opus', 'm4a', 'aac', 'mp3'):
            cfg['AudioFormat'] = 'opus'
        if cfg.get('AudioLayout') not in ('mirror', 'artist_album'):
            cfg['AudioLayout'] = 'mirror'
        cfg['Force10Bit'] = bool(cfg.get('Force10Bit', True))
        cfg['VmafAuto4k'] = bool(cfg.get('VmafAuto4k', True))
        cfg['VmafFastSample'] = bool(cfg.get('VmafFastSample', True))
        cfg['LutEnabled'] = bool(cfg.get('LutEnabled', False))
        cfg['MasterVerify'] = bool(cfg.get('MasterVerify', True))
        if cfg.get('LutInterp') not in ('tetrahedral', 'trilinear', 'pyramid', 'prism', 'nearest'):
            cfg['LutInterp'] = 'tetrahedral'
        cfg['RenameHead'] = str(cfg.get('RenameHead') or '')
        cfg['RenameTail'] = str(cfg.get('RenameTail') or '')
        try:
            cut_h = int(cfg.get('RenameDayCutoffHour', 0))
        except (TypeError, ValueError):
            cut_h = 0
        cfg['RenameDayCutoffHour'] = max(0, min(12, cut_h))
        if cfg.get('YtPrivacy') not in ('private', 'unlisted', 'public'):
            cfg['YtPrivacy'] = 'private'
        if cfg.get('YtSourceMode') not in ('auto', 'out', 'source'):
            cfg['YtSourceMode'] = 'auto'
        cfg['YtUploaderPath'] = str(cfg.get('YtUploaderPath') or '')
        cfg['YtSecretsPath'] = str(cfg.get('YtSecretsPath') or '')
        cfg['YtTokenPath'] = str(cfg.get('YtTokenPath') or '')
        t_tpl = str(cfg.get('YtTitleTemplate') or '').strip()
        cfg['YtTitleTemplate'] = t_tpl if t_tpl else '{nome}'
        cfg['YtDescription'] = str(cfg.get('YtDescription')) if cfg.get('YtDescription') is not None else '{nome}'
        cfg['YtPlaylistId'] = str(cfg.get('YtPlaylistId') or '')
        try:
            yt_rate = int(cfg.get('YtRateLimitKbps', 0))
            cfg['YtRateLimitKbps'] = yt_rate if yt_rate >= 0 else 0
        except (TypeError, ValueError):
            cfg['YtRateLimitKbps'] = 0
        try:
            yt_delay = int(cfg.get('YtDelaySec', 5))
            cfg['YtDelaySec'] = yt_delay if yt_delay >= 0 else 5
        except (TypeError, ValueError):
            cfg['YtDelaySec'] = 5
        cfg['YtNotify'] = bool(cfg.get('YtNotify', False))
    except Exception:
        return
    if path != config_path:
        save_config()

def save_config():
    try:
        with open(config_path, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, indent=4, ensure_ascii=False)
    except Exception:
        pass

# ----------------------------------------------------------------------------
#  UTILITA' E LAYOUT CENTRATO
# ----------------------------------------------------------------------------
BOX_WIDTH = 76

def get_console_width():
    try:
        return shutil.get_terminal_size(fallback=(80, 24)).columns
    except Exception:
        return 80

def get_box_pad(width=BOX_WIDTH):
    w = get_console_width()
    return ' ' * max(0, (w - width) // 2)

def write_box_top(width=BOX_WIDTH, color=CYAN):
    pad = get_box_pad(width)
    print_color(f"{pad}╭{'─' * (width - 2)}╮", color)

def write_box_sep(width=BOX_WIDTH, color=CYAN):
    pad = get_box_pad(width)
    print_color(f"{pad}├{'─' * (width - 2)}┤", color)

def write_box_bottom(width=BOX_WIDTH, color=CYAN):
    pad = get_box_pad(width)
    print_color(f"{pad}╰{'─' * (width - 2)}╯", color)

def write_box_line(text="", align="Left", color=RESET, border_color=CYAN, width=BOX_WIDTH):
    pad = get_box_pad(width)
    inner_w = width - 2
    if len(text) > inner_w:
        text = text[:inner_w - 3] + "..."
    rem = inner_w - len(text)
    if align == "Center":
        l_pad = rem // 2
        r_pad = rem - l_pad
    elif align == "Right":
        l_pad = rem
        r_pad = 0
    else:
        l_pad = 0
        r_pad = rem
    print(f"{pad}{border_color}│{RESET}{' ' * l_pad}{color}{text}{RESET}{' ' * r_pad}{border_color}│{RESET}")

def write_box_badged_line(label, badge, badge_color, detail, detail_color=GRAY, border_color=CYAN, width=BOX_WIDTH):
    pad = get_box_pad(width)
    inner_w = width - 2
    prefix = f"  {label:<8} : "
    badge_str = f"[{badge}]"
    used_len = len(prefix) + len(badge_str) + 1 + len(detail)
    if used_len > inner_w:
        max_d = inner_w - (len(prefix) + len(badge_str) + 1)
        detail = detail[:max_d - 3] + "..." if max_d > 3 else ""
    rem = max(0, inner_w - (len(prefix) + len(badge_str) + 1 + len(detail)))
    line = f"{pad}{border_color}│{GRAY}{prefix}{badge_color}{badge_str}{RESET} {detail_color}{detail}{' ' * rem}{border_color}│{RESET}"
    print(line)

def write_box_two_col(left, right, left_color=RESET, right_color=RESET, border_color=CYAN, width=BOX_WIDTH):
    pad = get_box_pad(width)
    inner_w = width - 2
    if (len(left) + len(right)) > inner_w:
        max_l = inner_w - len(right) - 3
        left = left[:max_l] + "..." if max_l > 0 else ""
    rem = max(1, inner_w - (len(left) + len(right)))
    line = f"{pad}{border_color}│{left_color}{left}{' ' * rem}{right_color}{right}{border_color}│{RESET}"
    print(line)

def read_box_prompt(prompt_text="Scelta"):
    pad = get_box_pad(BOX_WIDTH)
    print_color(f"\n{pad}{prompt_text}: ", CYAN, end="")
    try:
        r = input()
        if not r and not sys.stdin.isatty() and prompt_text == "Scelta":
            return "0"
        return r.strip() if r else ""
    except (EOFError, KeyboardInterrupt):
        return "0"

def write_centered_progress(current, total, file_name, bar_width=24):
    if total <= 0: total = 1
    pct = int(round((current / total) * 100))
    filled = int(round((current / total) * bar_width))
    filled = min(bar_width, max(0, filled))
    empty = bar_width - filled
    bar = ('█' * filled) + ('░' * empty)
    prefix = f"[{bar}] {pct:3d}% ({current}/{total}) • "
    con_w = get_console_width()
    max_fn = con_w - len(prefix) - 4
    if max_fn > 3 and len(file_name) > max_fn:
        file_name = file_name[:max_fn - 3] + "..."
    text = prefix + file_name
    pad = ' ' * max(0, (con_w - len(text)) // 2)
    print()
    print_color(f"{pad}{text}", CYAN)

def wait_enter():
    pad = get_box_pad(BOX_WIDTH)
    try:
        input(f"\n{pad}\033[90mPremi Invio per continuare...\033[0m")
    except (EOFError, KeyboardInterrupt):
        pass

def read_default(prompt, default):
    r = input(f"{prompt} [{default}]: ")
    if not r or r.isspace():
        return str(default)
    return r.strip()

def read_int_range(prompt, current, min_val, max_val):
    while True:
        r = read_default(f"{prompt} ({min_val}-{max_val})", current)
        try:
            n = int(r)
            if min_val <= n <= max_val:
                return n
        except ValueError:
            pass
        print_color("  Valore non valido.", YELLOW)

def format_on_off(v):
    return 'SI' if v else 'NO'

def get_out_dir():
    if cfg['OutDir']:
        return cfg['OutDir'].rstrip('/\\')
    return str(Path(cfg['SourceDir']) / 'out')

def get_master_out_dir():
    if cfg['OutDir']:
        return str(Path(cfg['OutDir'].rstrip('/\\')) / 'colored')
    return str(Path(cfg['SourceDir']) / 'colored')

def get_active_lut_path():
    if not bool(cfg.get('LutEnabled', False)):
        return None
    p = str(cfg.get('LutPath') or '').strip()
    if p and os.path.isfile(p):
        return p
    return None

def format_lut_filter_path(path):
    s = str(path).replace('\\', '/')
    # Due livelli di escaping libavfilter: Level 1 (grafo: \, \; \[ \] \\) + Level 2 (opzione lut3d: \: \')
    s = s.replace(':', '\\\\:').replace("'", "\\\\\\'")
    for ch in (',', ';', '[', ']'):
        s = s.replace(ch, '\\' + ch)
    return s

def get_lut_filter_chain(lut_path, info=None, out_pix_fmt='', fallback=False):
    esc = format_lut_filter_path(lut_path)
    interp = cfg.get('LutInterp', 'tetrahedral')
    if interp not in ('tetrahedral', 'trilinear', 'pyramid', 'prism', 'nearest'):
        interp = 'tetrahedral'
    if fallback:
        chain = f"format=rgb48le,lut3d=file={esc}:interp={interp},setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
        if out_pix_fmt:
            chain += f",format={out_pix_fmt}"
        return chain
    sp = str((info or {}).get('Space') or 'bt709').lower()
    if sp in ('bt2020nc', 'bt2020c'):
        in_mat = 'bt2020'
    elif sp in ('smpte170m', 'bt470bg'):
        in_mat = 'bt601'
    else:
        in_mat = 'bt709'
    rng = str((info or {}).get('Range') or 'tv').lower()
    in_rng = 'full' if rng == 'pc' else 'tv'
    chain = (
        f"scale=in_color_matrix={in_mat}:in_range={in_rng}:flags=accurate_rnd+full_chroma_int,"
        f"format=gbrp10le,lut3d=file={esc}:interp={interp},"
        f"scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,"
        f"setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
    )
    if out_pix_fmt:
        chain += f",format={out_pix_fmt}"
    return chain

def get_audio_format_spec(fmt=None):
    if not fmt:
        fmt = cfg.get('AudioFormat', 'opus')
    f = str(fmt).lower()
    if f == 'm4a':
        return {'Key': 'm4a', 'Ext': '.m4a', 'Codec': 'aac', 'Muxer': 'ipod', 'Label': 'M4A (AAC)', 'DefaultDir': 'm4a', 'DefaultBitrate': 192, 'Bitrates': (128, 160, 192, 256, 320)}
    elif f == 'aac':
        return {'Key': 'aac', 'Ext': '.aac', 'Codec': 'aac', 'Muxer': 'adts', 'Label': 'AAC (.aac)', 'DefaultDir': 'aac', 'DefaultBitrate': 192, 'Bitrates': (128, 160, 192, 256, 320)}
    elif f == 'mp3':
        return {'Key': 'mp3', 'Ext': '.mp3', 'Codec': 'libmp3lame', 'Muxer': 'mp3', 'Label': 'MP3 (LAME)', 'DefaultDir': 'mp3', 'DefaultBitrate': 192, 'Bitrates': (128, 160, 192, 256, 320)}
    else:
        return {'Key': 'opus', 'Ext': '.opus', 'Codec': 'libopus', 'Muxer': 'opus', 'Label': 'Opus', 'DefaultDir': 'opus', 'DefaultBitrate': 160, 'Bitrates': (96, 128, 160, 192, 256)}

def get_opus_dir():
    spec = get_audio_format_spec(cfg.get('AudioFormat', 'opus'))
    sub = cfg.get('AudioOutDir', '').strip()
    if not sub:
        sub = spec['DefaultDir']
    if os.path.isabs(sub):
        return sub.rstrip('/\\')
    return str(Path(cfg['SourceDir']) / sub)

def test_audio_encoder_available(fmt=None):
    if not has_ffmpeg:
        return False
    spec = get_audio_format_spec(fmt)
    k = spec['Key']
    if k == 'mp3':
        return has_mp3
    if k in ('m4a', 'aac'):
        return has_aac
    return has_opus

def remove_source_file(src_path, dst_path):
    if not src_path or not dst_path:
        return False
    try:
        sp = os.path.abspath(str(src_path))
        dp = os.path.abspath(str(dst_path))
        if sp.lower() == dp.lower() if os.name == 'nt' else sp == dp:
            return False
        if not os.path.isfile(dp) or os.path.getsize(dp) <= 0:
            return False
        if not os.path.isfile(sp):
            return False
        try:
            os.remove(sp)
            return not os.path.exists(sp)
        except OSError:
            os.chmod(sp, 0o666)
            os.remove(sp)
            return not os.path.exists(sp)
    except Exception:
        return False

def is_under(path, directory):
    if not directory or not path:
        return False
    d = str(directory).rstrip('/\\') + os.sep
    p = str(path)
    return p.lower().startswith(d.lower()) if os.name == 'nt' else p.startswith(d)

def format_table(rows, columns):
    if not rows:
        return ""
    col_widths = {c: len(c) for c in columns}
    for r in rows:
        for c in columns:
            val = str(r.get(c, ''))
            if len(val) > col_widths[c]:
                col_widths[c] = len(val)
    
    header = "  ".join(c.ljust(col_widths[c]) for c in columns)
    lines = [header, "-" * len(header)]
    for r in rows:
        line = "  ".join(str(r.get(c, '')).ljust(col_widths[c]) for c in columns)
        lines.append(line)
    return "\n".join(lines)

# ----------------------------------------------------------------------------
#  CONTROLLO STRUMENTI
# ----------------------------------------------------------------------------
has_x265 = False
has_vmaf = False
has_lut3d = False
nvenc_works = False
qsv_works = False
has_opus = False
has_mp3 = False
has_aac = False

has_ffmpeg = False
magick_exe = None
magick_ssim = False
exiftool_exe = None
yt_uploader_exe = None
yt_uploader_ver = ''

def resolve_yt_uploader():
    cands = []
    cfg_path = str(cfg.get('YtUploaderPath') or '').strip().strip('"').strip("'")
    if cfg_path:
        cands.append(cfg_path)
    bin_name = 'youtubeuploader.exe' if os.name == 'nt' else 'youtubeuploader'
    cands.append(str(script_dir / 'youtube' / bin_name))
    cands.append(str(script_dir / bin_name))
    which_bin = shutil.which('youtubeuploader')
    if which_bin:
        cands.append(which_bin)
    if os.name == 'nt':
        cands.append(r'C:\Users\thoma\Videos\uploader\youtubeuploader.exe')
    else:
        cands.append('/usr/local/bin/youtubeuploader')
        cands.append(str(Path.home() / '.local' / 'bin' / 'youtubeuploader'))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None

def resolve_yt_secrets(uploader_exe=None):
    cands = []
    cfg_path = str(cfg.get('YtSecretsPath') or '').strip().strip('"').strip("'")
    if cfg_path:
        cands.append(cfg_path)
    cands.append(str(script_dir / 'youtube' / 'client_secrets.json'))
    cands.append(str(script_dir / 'client_secrets.json'))
    if uploader_exe:
        cands.append(str(Path(uploader_exe).parent / 'client_secrets.json'))
    cands.append(str(Path.home() / '.config' / 'youtubeuploader' / 'client_secrets.json'))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None

def resolve_yt_token(secrets_path=None):
    cfg_path = str(cfg.get('YtTokenPath') or '').strip().strip('"').strip("'")
    if cfg_path:
        return cfg_path
    if secrets_path:
        return str(Path(secrets_path).parent / 'request.token')
    return str(script_dir / 'youtube' / 'request.token')

def test_tools():
    global has_ffmpeg, has_x265, has_vmaf, has_lut3d, nvenc_works, qsv_works, has_opus, has_mp3, has_aac, magick_exe, magick_ssim, exiftool_exe, yt_uploader_exe, yt_uploader_ver
    
    has_ffmpeg = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))
    magick_exe = shutil.which('magick')
    exiftool_exe = shutil.which('exiftool')
    yt_uploader_exe = resolve_yt_uploader()
    yt_uploader_ver = ''
    if yt_uploader_exe:
        try:
            vres = subprocess.run([yt_uploader_exe, '-version'], capture_output=True, text=True, encoding='utf-8', errors='replace')
            vout = (vres.stdout or '') + (vres.stderr or '')
            m_ver = re.search(r'([0-9]+\.[0-9]+(?:\.[0-9]+)?)', vout)
            if m_ver:
                yt_uploader_ver = m_ver.group(1)
        except Exception:
            pass

    if not has_ffmpeg and not magick_exe and not yt_uploader_exe:
        print_color("ERRORE: ne' ffmpeg/ffprobe, ne' ImageMagick (magick), ne' youtubeuploader trovati nel PATH.", RED)
        return False

    if has_ffmpeg:
        try:
            enc_res = subprocess.run(['ffmpeg', '-hide_banner', '-encoders'], capture_output=True, text=True)
            enc = enc_res.stdout + enc_res.stderr
            flt_res = subprocess.run(['ffmpeg', '-hide_banner', '-filters'], capture_output=True, text=True)
            flt = flt_res.stdout + flt_res.stderr
            has_x265 = 'libx265' in enc
            has_vmaf = 'libvmaf' in flt
            has_lut3d = bool(re.search(r'\blut3d\b', flt))
            has_opus = 'libopus' in enc
            has_mp3 = 'libmp3lame' in enc
            has_aac = bool(re.search(r'\baac\b', enc))
            
            if 'hevc_nvenc' in enc:
                nv_cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-f', 'lavfi', '-i', 'color=c=black:s=1280x720:d=0.2',
                          '-vf', 'format=p010le', '-c:v', 'hevc_nvenc', '-profile:v', 'main10', '-f', 'null', '-']
                res_nv = subprocess.run(nv_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if res_nv.returncode == 0:
                    nvenc_works = True
                else:
                    nv_cmd8 = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-f', 'lavfi', '-i', 'color=c=black:s=1280x720:d=0.2',
                               '-vf', 'format=nv12', '-c:v', 'hevc_nvenc', '-profile:v', 'main', '-f', 'null', '-']
                    res_nv8 = subprocess.run(nv_cmd8, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    nvenc_works = (res_nv8.returncode == 0)

            if 'hevc_qsv' in enc:
                qsv_cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-f', 'lavfi', '-i', 'color=c=black:s=1280x720:d=0.2']
                if os.path.exists('/dev/dri/renderD128'):
                    qsv_cmd.extend(['-qsv_device', '/dev/dri/renderD128'])
                qsv_cmd.extend(['-vf', 'format=p010le', '-c:v', 'hevc_qsv', '-profile:v', 'main10', '-f', 'null', '-'])
                res = subprocess.run(qsv_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                qsv_works = (res.returncode == 0)
        except Exception:
            pass

    if magick_exe:
        try:
            res = subprocess.run([magick_exe, '-list', 'metric'], capture_output=True, text=True)
            magick_ssim = 'SSIM' in res.stdout or 'SSIM' in res.stderr
        except Exception:
            pass

    return True

def resolve_encoder():
    enc = cfg['Encoder']
    if enc == 'nvenc':
        return 'nvenc' if nvenc_works else None
    if enc == 'qsv':
        return 'qsv' if qsv_works else None
    if enc == 'x265':
        return 'x265' if has_x265 else None
    
    if nvenc_works: return 'nvenc'
    if qsv_works: return 'qsv'
    if has_x265: return 'x265'
    return None

# ----------------------------------------------------------------------------
#  ANALISI FILE
# ----------------------------------------------------------------------------
def get_video_info(path):
    cmd = ['ffprobe', '-v', 'error', '-select_streams', 'v:0', 
           '-show_entries', 'stream=codec_name,pix_fmt,width,height,avg_frame_rate,color_range,color_space,color_transfer,color_primaries:format=duration',
           '-of', 'json', path]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True)
        o = json.loads(res.stdout)
    except Exception:
        return None

    if not o or 'streams' not in o or len(o['streams']) == 0:
        return None

    s = o['streams'][0]
    fps = 0.0
    afr = s.get('avg_frame_rate', '')
    if '/' in afr:
        num, den = afr.split('/')
        if den != '0':
            fps = float(num) / float(den)
            
    dur = 0.0
    try:
        dur = float(o.get('format', {}).get('duration', 0))
    except (ValueError, TypeError):
        pass

    acodec = None
    ach = 0
    cmd_audio = ['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=codec_name,channels', '-of', 'json', path]
    try:
        res_a = subprocess.run(cmd_audio, capture_output=True, text=True)
        ao = json.loads(res_a.stdout)
        if ao and 'streams' in ao and len(ao['streams']) > 0:
            ac_stream = ao['streams'][0]
            acodec = ac_stream.get('codec_name')
            ach = int(ac_stream.get('channels', 0))
    except Exception:
        pass

    return {
        'Codec': s.get('codec_name'),
        'PixFmt': s.get('pix_fmt'),
        'Width': s.get('width'),
        'Height': s.get('height'),
        'Fps': fps,
        'Duration': dur,
        'ACodec': acodec,
        'AChannels': ach,
        'Range': s.get('color_range'),
        'Space': s.get('color_space'),
        'Trc': s.get('color_transfer'),
        'Prim': s.get('color_primaries')
    }

def get_color_args(info, lut_active=False):
    if lut_active:
        return ['-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709', '-color_range', 'tv']
    a = []
    if info.get('Prim') and info['Prim'] != 'unknown':
        a.extend(['-color_primaries', info['Prim']])
    if info.get('Trc') and info['Trc'] != 'unknown':
        trc = info['Trc']
        if cfg['NormalizeXvYCC'] and trc == 'iec61966-2-4':
            trc = 'bt709'
        a.extend(['-color_trc', trc])
    if info.get('Space') and info['Space'] != 'unknown':
        a.extend(['-colorspace', info['Space']])
    if info.get('Range') in ['tv', 'pc']:
        a.extend(['-color_range', info['Range']])
    return a

def test_audio_to_aac(info):
    if not info.get('ACodec'):
        return False
    ok_layout = (info['AChannels'] <= 2 or info['AChannels'] == 6)
    mode = cfg['AudioMode']
    if mode == 'copy':
        return False
    if mode == 'aac':
        return ok_layout
    return (str(info['ACodec']).startswith('pcm') and ok_layout)

def copy_sidecars(file_path, dst_dir):
    p = Path(file_path)
    base = p.stem
    exts = [e.lower() for e in cfg['SidecarExts']]
    try:
        for f in p.parent.iterdir():
            if f.is_file() and f.name.lower().startswith(base.lower()) and f.suffix.lower() in exts:
                dst_file = Path(dst_dir) / f.name
                if not dst_file.exists():
                    shutil.copy2(f, dst_file)
    except Exception:
        pass

def get_media_files(kind='video'):
    src = Path(cfg['SourceDir'])
    if not src.is_dir():
        return []
    
    if kind == 'photo':
        exts = [e.lower() for e in cfg['PhotoExtensions']]
    elif kind == 'audio':
        exts = [e.lower() for e in cfg['OpusExtensions']]
    else:
        exts = [e.lower() for e in cfg['Extensions']]

    exclude = [
        get_out_dir(),
        get_master_out_dir(),
        str(src / 'colored'),
        get_opus_dir(),
        str(src / 'opus'),
        str(src / 'm4a'),
        str(src / 'aac'),
        str(src / 'mp3'),
        str(src / 'out')
    ]
    
    do_recurse = bool(cfg['Recurse'] or (kind == 'audio' and cfg.get('AudioLayout') == 'artist_album'))
    files = []
    iterator = src.rglob('*') if do_recurse else src.iterdir()
    for f in iterator:
        if f.is_file() and f.suffix.lower() in exts:
            if not any(is_under(f, d) for d in exclude):
                files.append(f)
    if kind == 'audio' and not files and not do_recurse:
        for f in src.rglob('*'):
            if f.is_file() and f.suffix.lower() in exts:
                if not any(is_under(f, d) for d in exclude):
                    files.append(f)
    files.sort()
    return files

# ----------------------------------------------------------------------------
#  ENCODE
# ----------------------------------------------------------------------------
def invoke_encode(src, dst, info, enc, q, duration=0, lut_path=''):
    part = dst + ".part"
    fmt = 'mov' if dst.lower().endswith('.mov') else 'mp4'
    pix_fmt = str(info.get('PixFmt') or '')
    is10 = '10' in pix_fmt
    out10 = is10 or bool(cfg.get('Force10Bit', True))
    upconvert10 = out10 and (not is10)
    chroma_non420 = ('422' in pix_fmt or '444' in pix_fmt)
    has_lut = bool(str(lut_path or '').strip())

    base = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-stats', '-y']
    maps = ['-map', '0:V:0', '-map', '0:a?', '-dn', '-map_metadata', '0']
    
    audio = ['-c:a', 'copy']
    if test_audio_to_aac(info):
        audio = ['-c:a', 'aac', '-b:a', f"{cfg['AacBitrate']}k"]
        
    mux = ['-fps_mode', 'passthrough', '-movflags', 'use_metadata_tags+faststart', '-tag:v', 'hvc1'] + get_color_args(info, has_lut) + audio + ['-f', fmt]
    dur_arg = ['-t', str(duration)] if duration > 0 else []

    attempts = []
    if enc == 'nvenc':
        prof = 'main10' if out10 else 'main'
        sw_fmt = 'p010le' if out10 else 'nv12'
        preset = cfg.get('NvencPreset', 'p7')
        venc_hq = ['-c:v', 'hevc_nvenc', '-profile:v', prof, '-preset', preset,
                   '-tune', 'hq', '-rc', 'vbr', '-cq', str(q), '-b:v', '0',
                   '-bf', '3', '-b_ref_mode', 'middle',
                   '-multipass', 'fullres', '-rc-lookahead', '32', '-spatial-aq', '1', '-temporal-aq', '1']
        venc_safe = ['-c:v', 'hevc_nvenc', '-profile:v', prof, '-preset', preset,
                     '-rc', 'vbr', '-cq', str(q), '-b:v', '0']
        if has_lut:
            vf1 = get_lut_filter_chain(lut_path, info, out_pix_fmt=sw_fmt)
            vf2 = get_lut_filter_chain(lut_path, info, out_pix_fmt=sw_fmt, fallback=True)
            attempts.append({'pre': [], 'vf': ['-vf', vf1], 'venc': venc_hq})
            attempts.append({'pre': [], 'vf': ['-vf', vf2], 'venc': venc_safe})
        else:
            if not chroma_non420 and not upconvert10:
                attempts.append({'pre': ['-hwaccel', 'cuda', '-hwaccel_output_format', 'cuda'], 'vf': [], 'venc': venc_hq})
            attempts.append({'pre': [], 'vf': ['-vf', f"format={sw_fmt}"], 'venc': venc_hq})
            attempts.append({'pre': [], 'vf': ['-vf', f"format={sw_fmt}"], 'venc': venc_safe})
    elif enc == 'qsv':
        prof = 'main10' if out10 else 'main'
        sw_fmt = 'p010le' if out10 else 'nv12'
        venc = ['-c:v', 'hevc_qsv', '-profile:v', prof, '-preset', 'veryslow', '-global_quality', str(q)]
        venc_safe = ['-c:v', 'hevc_qsv', '-profile:v', prof, '-global_quality', str(q)]
        qsv_pre = ['-qsv_device', '/dev/dri/renderD128'] if os.path.exists('/dev/dri/renderD128') else []

        if has_lut:
            vf1 = get_lut_filter_chain(lut_path, info, out_pix_fmt=sw_fmt)
            vf2 = get_lut_filter_chain(lut_path, info, out_pix_fmt=sw_fmt, fallback=True)
            attempts.append({'pre': list(qsv_pre), 'vf': ['-vf', vf1], 'venc': venc})
            attempts.append({'pre': list(qsv_pre), 'vf': ['-vf', vf2], 'venc': venc})
            attempts.append({'pre': list(qsv_pre), 'vf': ['-vf', vf2], 'venc': venc_safe})
        else:
            if not chroma_non420 and not upconvert10:
                a1_pre = ['-hwaccel', 'qsv', '-hwaccel_output_format', 'qsv'] + qsv_pre
                attempts.append({'pre': a1_pre, 'vf': [], 'venc': venc})
            attempts.append({'pre': list(qsv_pre), 'vf': ['-vf', f"format={sw_fmt}"], 'venc': venc})
            attempts.append({'pre': list(qsv_pre), 'vf': ['-vf', f"format={sw_fmt}"], 'venc': venc_safe})
    else:
        if out10:
            pix = 'yuv420p10le'
        elif chroma_non420:
            pix = 'yuv420p'
        else:
            pix = info.get('PixFmt') or 'yuv420p'
        venc = ['-c:v', 'libx265', '-preset', cfg['X265Preset'], '-crf', str(q), '-pix_fmt', pix, '-x265-params', 'log-level=error']
        if has_lut:
            vf1 = get_lut_filter_chain(lut_path, info, out_pix_fmt=pix)
            vf2 = get_lut_filter_chain(lut_path, info, out_pix_fmt=pix, fallback=True)
            attempts.append({'pre': [], 'vf': ['-vf', vf1], 'venc': venc})
            attempts.append({'pre': [], 'vf': ['-vf', vf2], 'venc': venc})
        else:
            attempts.append({'pre': [], 'vf': [], 'venc': venc})

    try:
        for a in attempts:
            ff_args = base + a['pre'] + ['-noautorotate', '-i', src] + maps + a['vf'] + a['venc'] + mux + dur_arg + [part]
            res = subprocess.run(ff_args)
            if res.returncode == 0 and os.path.exists(part):
                os.replace(part, dst)
                return True
            if os.path.exists(part):
                os.remove(part)
        return False
    except KeyboardInterrupt:
        if os.path.exists(part):
            os.remove(part)
        raise
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except Exception:
                pass

# ----------------------------------------------------------------------------
#  VMAF
# ----------------------------------------------------------------------------
def measure_vmaf_segment(dist, ref, sub, duration=0, lut_path='', info=None, start_sec=0.0):
    threads = os.cpu_count() or 4
    has_lut = bool(str(lut_path or '').strip())
    seek_arg = ['-ss', f"{float(start_sec):.2f}".rstrip('0').rstrip('.')] if start_sec > 0 else []
    dur_arg = ['-t', f"{float(duration):g}"] if duration > 0 else []
    max_dim = max(int((info or {}).get('Width') or 0), int((info or {}).get('Height') or 0))
    use_4k = bool(cfg.get('VmafAuto4k', True)) and max_dim >= 3840
    model_specs = ["model='version=vmaf_4k_v0.6.1':", ''] if use_4k else ['']

    if has_lut:
        out10 = (info and '10' in str(info.get('PixFmt') or '')) or bool(cfg.get('Force10Bit', True))
        vmaf_pix = 'yuv420p10le' if out10 else 'yuv420p'
        chains = [
            get_lut_filter_chain(lut_path, info, out_pix_fmt=vmaf_pix),
            get_lut_filter_chain(lut_path, info, out_pix_fmt=vmaf_pix, fallback=True),
        ]
        for ref_lut in chains:
            for model_spec in model_specs:
                if sub > 1:
                    # Sottocampiona prima di lut3d su entrambi i flussi: evita di calcolare la LUT sui frame saltati (2.5-4x piu' veloce)
                    filter_str = f"[0:v:0]framestep={sub},setpts=PTS-STARTPTS[dist];[1:v:0]framestep={sub},{ref_lut},setpts=PTS-STARTPTS[ref];[dist][ref]libvmaf={model_spec}n_threads={threads}:n_subsample=1"
                elif start_sec > 0:
                    filter_str = f"[0:v:0]setpts=PTS-STARTPTS[dist];[1:v:0]{ref_lut},setpts=PTS-STARTPTS[ref];[dist][ref]libvmaf={model_spec}n_threads={threads}:n_subsample=1"
                else:
                    filter_str = f"[1:v:0]{ref_lut}[ref];[0:v:0][ref]libvmaf={model_spec}n_threads={threads}:n_subsample=1"
                ff_args = ['ffmpeg', '-hide_banner', '-nostats', '-noautorotate'] + seek_arg + dur_arg + ['-i', dist] + \
                          ['-noautorotate'] + seek_arg + dur_arg + ['-i', ref] + \
                          ['-lavfi', filter_str, '-an', '-sn', '-dn', '-f', 'null', '-']
                try:
                    res = subprocess.run(ff_args, capture_output=True, text=True)
                    m = re.search(r'VMAF score:\s*([\d\.,]+)', res.stdout + "\n" + res.stderr)
                    if m:
                        return float(m.group(1).replace(',', '.'))
                except Exception:
                    pass
        return None

    hwaccels = []
    if nvenc_works:
        hwaccels.append('cuda')
    hwaccels.append('none')

    for model_spec in model_specs:
        if start_sec > 0:
            filter_str = f"[0:v:0]setpts=PTS-STARTPTS[dist];[1:v:0]setpts=PTS-STARTPTS[ref];[dist][ref]libvmaf={model_spec}n_threads={threads}:n_subsample={sub}"
        else:
            filter_str = f"[0:v:0][1:v:0]libvmaf={model_spec}n_threads={threads}:n_subsample={sub}"
        for hw in hwaccels:
            pre = ['-hwaccel', 'cuda'] if hw == 'cuda' else []
            ff_args = ['ffmpeg', '-hide_banner', '-nostats'] + pre + ['-noautorotate'] + seek_arg + dur_arg + ['-i', dist] + \
                      pre + ['-noautorotate'] + seek_arg + dur_arg + ['-i', ref] + \
                      ['-lavfi', filter_str, '-an', '-sn', '-dn', '-f', 'null', '-']
            try:
                res = subprocess.run(ff_args, capture_output=True, text=True)
                m = re.search(r'VMAF score:\s*([\d\.,]+)', res.stdout + "\n" + res.stderr)
                if m:
                    return float(m.group(1).replace(',', '.'))
            except Exception:
                pass
    return None

def measure_vmaf(dist, ref, sub, duration=0, lut_path='', info=None):
    dur = float((info or {}).get('Duration') or 0.0)
    if bool(cfg.get('VmafFastSample', True)) and duration <= 0 and dur > 45.0:
        win_dur = 10.0
        s1 = round(max(2.0, dur * 0.15), 2)
        s2 = round(max(s1 + 11.0, (dur * 0.50) - 5.0), 2)
        s3 = round(min(dur - 11.0, max(s2 + 11.0, (dur * 0.85) - 5.0)), 2)
        scores = []
        for ss in (s1, s2, s3):
            v = measure_vmaf_segment(dist, ref, sub, duration=win_dur, lut_path=lut_path, info=info, start_sec=ss)
            if v is not None:
                scores.append(v)
        if len(scores) >= 2:
            return sum(scores) / len(scores)
    return measure_vmaf_segment(dist, ref, sub, duration=duration, lut_path=lut_path, info=info, start_sec=0.0)

# ----------------------------------------------------------------------------
#  LOG INCREMENTALE E RIPRESA DA LOG PRECEDENTI
# ----------------------------------------------------------------------------
def parse_float_safe(val):
    if val is None:
        return None
    s = str(val).strip()
    if not s or s == '-':
        return None
    try:
        return float(s.replace(',', '.'))
    except ValueError:
        return None

def log_cache_key(rel_path):
    if not rel_path:
        return ''
    return str(rel_path).strip().replace('\\', '/').lstrip('/').lower()

def mb_match(a, b):
    return abs(a - b) < 0.051

def log_row_has_metric(row, kind):
    if not row:
        return False
    if kind == 'video':
        return parse_float_safe(row.get('VMAF')) is not None
    if kind == 'photo':
        ssim = parse_float_safe(row.get('SSIM'))
        meta = str(row.get('Meta') or '').strip()
        return ssim is not None and bool(meta) and meta != '-'
    return False

def log_row_is_larger_skip(row):
    if not row:
        return False
    return str(row.get('Status') or '').strip().startswith('SALTATO: output piu grande')

def load_batch_log_cache(out_root, kind):
    cache = {}
    if not out_root or not os.path.isdir(out_root) or kind not in ('video', 'photo'):
        return cache
    prefix = f"log_{kind}_"
    try:
        log_files = sorted(
            f for f in os.listdir(out_root)
            if f.startswith(prefix) and f.endswith('.csv') and os.path.isfile(os.path.join(out_root, f))
        )
    except Exception:
        return cache
    for fname in log_files:
        fpath = os.path.join(out_root, fname)
        try:
            with open(fpath, 'r', encoding='utf-8-sig', newline='') as f:
                reader = csv.DictReader(f)
                for r in reader:
                    if not r:
                        continue
                    key = log_cache_key(r.get('File'))
                    if not key:
                        continue
                    st = str(r.get('Status') or '').strip()
                    if log_row_has_metric(r, kind) or log_row_is_larger_skip(r):
                        cache[key] = r
                    elif st.startswith('COMPRESSO') or st.startswith('MASTER COLORATO'):
                        cache.pop(key, None)
        except Exception:
            continue
    return cache

def append_batch_log_row(log_file, cols, row):
    if not log_file or not cols or not row:
        return False
    try:
        need_header = (not os.path.exists(log_file)) or os.path.getsize(log_file) == 0
        with open(log_file, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
            if need_header:
                writer.writeheader()
            writer.writerow(row)
        return True
    except Exception as ex:
        print_color(f"   avviso: impossibile aggiornare il log CSV ({ex})", YELLOW)
        return False

def get_video_target_params(mode, enc):
    if mode == 'master':
        if enc == 'nvenc':
            return int(cfg['MasterNvencCq']), 10, 2
        if enc == 'qsv':
            return int(cfg['MasterQsvQuality']), 10, 2
        return int(cfg['MasterX265Crf']), 10, 2
    if enc == 'nvenc':
        return int(cfg['NvencCq']), 14, 3
    if enc == 'qsv':
        return int(cfg['QsvQuality']), 15, 3
    return int(cfg['X265Crf']), 12, 2

def get_video_log_cache_match(file_path, mode, enc, src_root, out_root, log_cache):
    if not log_cache or cfg['Overwrite']:
        return None
    src_str = str(file_path)
    rel = src_str[len(src_root):].lstrip('/\\')
    key = log_cache_key(rel)
    cached = log_cache.get(key)
    if not cached:
        return None

    dst = os.path.join(out_root, rel)
    exists = os.path.exists(dst)
    try:
        f_size = os.path.getsize(src_str)
    except OSError:
        return None
    in_mb = round(f_size / (1024 * 1024), 1)
    c_in = parse_float_safe(cached.get('InMB'))
    if c_in is None or not mb_match(c_in, in_mb):
        return None

    lut_path = get_active_lut_path() or ''
    has_lut = bool(lut_path)
    do_verify = (mode in ('full', 'verify')) or (mode == 'master' and has_vmaf and bool(cfg.get('MasterVerify', True)))

    if exists and do_verify and log_row_has_metric(cached, 'video'):
        try:
            out_len = os.path.getsize(dst)
        except OSError:
            return None
        out_mb = round(out_len / (1024 * 1024), 1)
        c_out = parse_float_safe(cached.get('OutMB'))
        if c_out is not None and mb_match(c_out, out_mb):
            vmaf = parse_float_safe(cached.get('VMAF'))
            saved = round((1 - out_len / f_size) * 100, 0) if f_size > 0 else 0
            q_val = str(cached.get('Quality') or '').strip() or '-'
            a_val = str(cached.get('Audio') or '').strip() or '-'
            status = 'SOTTO SOGLIA (da log)' if vmaf < float(cfg['VmafThreshold']) else 'OK (da log)'
            return {
                'File': rel, 'InMB': in_mb, 'OutMB': out_mb, 'Saved': saved,
                'Quality': q_val, 'VMAF': round(vmaf, 2), 'Audio': a_val, 'Status': status
            }

    if not exists and mode in ('compress', 'full') and not has_lut and log_row_is_larger_skip(cached):
        q, _, _ = get_video_target_params(mode, enc)
        c_q = parse_float_safe(cached.get('Quality'))
        if c_q is not None and int(c_q) == q:
            a_val = str(cached.get('Audio') or '').strip() or '-'
            vmaf = parse_float_safe(cached.get('VMAF'))
            return {
                'File': rel, 'InMB': in_mb, 'OutMB': None, 'Saved': None,
                'Quality': int(c_q), 'VMAF': round(vmaf, 2) if vmaf is not None else None,
                'Audio': a_val, 'Status': 'SALTATO: output piu grande (da log)'
            }

    return None

def get_photo_log_cache_match(file_path, mode, src_root, out_root, log_cache):
    if not log_cache or cfg['Overwrite']:
        return None
    src_str = str(file_path)
    rel = src_str[len(src_root):].lstrip('/\\')
    key = log_cache_key(rel)
    cached = log_cache.get(key)
    if not cached:
        return None

    dst = os.path.join(out_root, rel)
    exists = os.path.exists(dst)
    try:
        f_size = os.path.getsize(src_str)
    except OSError:
        return None
    in_mb = round(f_size / (1024 * 1024), 1)
    c_in = parse_float_safe(cached.get('InMB'))
    if c_in is None or not mb_match(c_in, in_mb):
        return None

    if exists and mode in ('full', 'verify') and cfg['PhotoVerify'] and log_row_has_metric(cached, 'photo'):
        try:
            out_len = os.path.getsize(dst)
        except OSError:
            return None
        out_mb = round(out_len / (1024 * 1024), 1)
        c_out = parse_float_safe(cached.get('OutMB'))
        if c_out is not None and mb_match(c_out, out_mb):
            ssim = parse_float_safe(cached.get('SSIM'))
            meta_txt = str(cached.get('Meta') or '').strip()
            saved = round((1 - out_len / f_size) * 100, 0) if f_size > 0 else 0
            q_val = str(cached.get('Quality') or '').strip() or '-'
            if ssim < float(cfg['PhotoSsim']):
                status = 'SOTTO SOGLIA (da log)'
            elif meta_txt.startswith('MANCANO'):
                status = 'CONTROLLA METADATI (da log)'
            else:
                status = 'OK (da log)'
            return {
                'File': rel, 'InMB': in_mb, 'OutMB': out_mb, 'Saved': saved,
                'Quality': q_val, 'SSIM': round(ssim, 4), 'Meta': meta_txt, 'Status': status
            }

    if not exists and mode == 'full' and log_row_is_larger_skip(cached):
        c_q = parse_float_safe(cached.get('Quality'))
        if c_q is not None and int(c_q) == int(cfg['PhotoQuality']):
            ssim = parse_float_safe(cached.get('SSIM'))
            meta_txt = str(cached.get('Meta') or '').strip() or '-'
            return {
                'File': rel, 'InMB': in_mb, 'OutMB': None, 'Saved': None,
                'Quality': int(c_q), 'SSIM': round(ssim, 4) if ssim is not None else None,
                'Meta': meta_txt, 'Status': 'SALTATO: output piu grande (da log)'
            }

    return None

# ----------------------------------------------------------------------------
#  LAVORO SU UN SINGOLO FILE
# ----------------------------------------------------------------------------
def invoke_video_job(file_path, mode, enc, src_root, out_root, log_cache=None):
    src_str = str(file_path)
    rel = src_str[len(src_root):].lstrip('/\\')
    dst = os.path.join(out_root, rel)
    
    f_stat = os.stat(src_str)
    f_size = f_stat.st_size
    row = {'File': rel, 'InMB': round(f_size / (1024*1024), 1), 'OutMB': None,
           'Saved': None, 'Quality': '-', 'VMAF': None, 'Audio': '-', 'Status': ''}

    lut_path = get_active_lut_path() or ''
    has_lut = bool(lut_path)
    if mode == 'master' and not has_lut:
        row['Status'] = 'ERRORE: nessuna LUT attiva'
        return row

    cached_row = get_video_log_cache_match(file_path, mode, enc, src_root, out_root, log_cache)
    if cached_row is not None:
        return cached_row

    info = get_video_info(src_str)
    if not info:
        row['Status'] = 'ERRORE: nessun video'
        return row

    q, q_min, q_step = get_video_target_params(mode, enc)

    exists = os.path.exists(dst)
    encoded_now = False

    if mode == 'verify':
        if not exists:
            row['Status'] = 'MANCA OUTPUT'
            return row
    elif exists and not cfg['Overwrite']:
        row['Status'] = 'ESISTENTE'
    else:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        lut_note = f" + LUT {os.path.basename(lut_path)}" if has_lut else ''
        print_color(f"   encode q={q} ({enc}{lut_note}) ...", GRAY)
        pix_fmt_str = str(info.get('PixFmt') or '')
        trc_str = str(info.get('Trc') or '')
        if has_lut and (('10' not in pix_fmt_str) or (trc_str in ('arib-std-b67', 'smpte2084'))):
            print_color(f"   avviso: LUT attiva su sorgente 8-bit/HDR ({info.get('PixFmt')}, {info.get('Trc')}) -- verifica che sia davvero Log!", YELLOW)
        if '422' in pix_fmt_str or '444' in pix_fmt_str:
            print_color(f"   nota: sorgente {info.get('PixFmt')} -> convertita a 4:2:0 (compatibile con tutti i player)", YELLOW)
        
        if not invoke_encode(src_str, dst, info, enc, q, lut_path=lut_path):
            row['Status'] = 'ERRORE ffmpeg'
            return row
        
        encoded_now = True
        row['Quality'] = q
        row['Audio'] = f"AAC {cfg['AacBitrate']}k" if test_audio_to_aac(info) else 'copia'

    do_verify = (mode in ['full', 'verify']) or (mode == 'master' and has_vmaf and bool(cfg.get('MasterVerify', True)))
    if do_verify:
        v_tag = ' (3x10s)' if (bool(cfg.get('VmafFastSample', True)) and float(info.get('Duration') or 0) > 45.0) else ''
        print_color(f"   verifica VMAF{v_tag} ...", GRAY)
        v = measure_vmaf(dst, src_str, cfg['VmafSubsample'], lut_path=lut_path, info=info)
        tries = 0
        while encoded_now and cfg['AutoRetry'] and v is not None and v < cfg['VmafThreshold'] and tries < cfg['MaxRetries']:
            gap = float(cfg['VmafThreshold']) - v
            step_mult = 2 if gap >= 3.0 else 1
            new_q = max(q_min, q - (q_step * step_mult))
            if new_q >= q:
                break
            jump_note = ' (salto adattivo)' if step_mult > 1 else ''
            print_color(f"   VMAF {v:.2f} < {cfg['VmafThreshold']}: riprovo con q={new_q}{jump_note}", YELLOW)
            q = new_q
            if not invoke_encode(src_str, dst, info, enc, q, lut_path=lut_path):
                break
            row['Quality'] = q
            tries += 1
            v = measure_vmaf(dst, src_str, cfg['VmafSubsample'], lut_path=lut_path, info=info)
            
        row['VMAF'] = round(v, 2) if v is not None else None
        if v is None:
            row['Status'] = 'VMAF non letto'
        elif v < cfg['VmafThreshold']:
            row['Status'] = 'SOTTO SOGLIA'
        else:
            row['Status'] = 'OK'
    elif encoded_now:
        row['Status'] = 'MASTER COLORATO (non verificato)' if mode == 'master' else 'COMPRESSO (non verificato)'

    if os.path.exists(dst):
        out_len = os.path.getsize(dst)
        row['OutMB'] = round(out_len / (1024*1024), 1)
        row['Saved'] = round((1 - out_len / f_size) * 100, 0)
        allow_larger = (mode == 'master') or has_lut
        
        if encoded_now and not allow_larger and out_len >= f_size:
            os.remove(dst)
            row['Status'] = 'SALTATO: output piu grande'
            row['OutMB'] = None
            row['Saved'] = None
        elif encoded_now and cfg['PreserveDates']:
            try:
                os.utime(dst, (f_stat.st_atime, f_stat.st_mtime))
            except Exception:
                pass
                
        if encoded_now and cfg['CopySidecars'] and os.path.exists(dst):
            copy_sidecars(src_str, os.path.dirname(dst))

    return row

# ----------------------------------------------------------------------------
#  FOTO
# ----------------------------------------------------------------------------
def get_photo_info(path):
    cmd = [magick_exe, 'identify', '-format', '%w|%h|%Q|%[jpeg:sampling-factor]', f"{path}[0]"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True)
        lines = res.stdout.strip().split('\n')
        if not lines or not lines[0]:
            return None
        p = lines[0].strip().split('|')
        if len(p) < 3:
            return None
        w, h, q = int(p[0]), int(p[1]), int(p[2])
        samp = '2x2'
        if len(p) >= 4:
            m = re.match(r'^(\d+x\d+)', p[3])
            if m: samp = m.group(1)
        return {'Width': w, 'Height': h, 'Q': q, 'Sampling': samp}
    except Exception:
        return None

def invoke_photo_encode(src, dst, info, q):
    part = dst + ".part"
    il = 'JPEG' if cfg['PhotoProgressive'] else 'None'
    im = [magick_exe, src, '-quality', str(q), '-sampling-factor', info['Sampling'],
          '-interlace', il, '-define', 'jpeg:optimize-coding=true', f"JPEG:{part}"]
    try:
        res = subprocess.run(im, capture_output=True, text=True)
        if res.returncode == 0 and os.path.exists(part):
            os.replace(part, dst)
            return True
        for line in (res.stdout + res.stderr).splitlines()[:3]:
            print_color(f"   magick: {line}", GRAY)
        return False
    except KeyboardInterrupt:
        if os.path.exists(part): os.remove(part)
        raise
    finally:
        if os.path.exists(part):
            try: os.remove(part)
            except Exception: pass

def measure_ssim(a, b):
    cmd = [magick_exe, 'compare', '-metric', 'SSIM', a, b, 'null:']
    try:
        res = subprocess.run(cmd, capture_output=True, text=True)
        lines = (res.stdout + "\n" + res.stderr).splitlines()
        num_pat = r'[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?'
        for l in lines:
            m = re.match(rf"^\s*{num_pat}\s*\(\s*({num_pat})\s*\)", l)
            if m:
                d = float(m.group(1))
                return max(0.0, 1.0 - 2.0 * d)
            m = re.match(rf"^\s*({num_pat})\s*$", l)
            if m:
                return float(m.group(1))
    except Exception:
        pass
    return None

def get_exiftool_keys(path):
    s = set()
    try:
        res = subprocess.run([exiftool_exe, '-a', '-u', '-G1', '-s', path], capture_output=True, text=True)
        for line in res.stdout.splitlines():
            m = re.match(r'^\[([^\]]+)\]\s+(\S+)\s*:', line)
            if m:
                g, t = m.group(1), m.group(2)
                if not re.match(r'^(System|File|ExifTool|Composite|JFIF|MPF.*|MPImage.*|GoPro)$', g):
                    s.add(f"{g}:{t}")
    except Exception:
        pass
    return s

def get_exif_lines(path):
    try:
        res = subprocess.run([magick_exe, 'identify', '-format', '%[EXIF:*]', f"{path}[0]"], capture_output=True, text=True)
        return [l for l in res.stdout.splitlines() if '=' in l]
    except Exception:
        return []

def test_photo_metadata(src, dst):
    miss = 0
    total = 0
    if exiftool_exe:
        a = get_exiftool_keys(src)
        b = get_exiftool_keys(dst)
        total = len(a)
        miss = len(a - b)
    else:
        a = get_exif_lines(src)
        b = set(get_exif_lines(dst))
        total = len(a)
        miss = sum(1 for line in a if line not in b)
        
    if total == 0:
        txt = 'n/d'
    elif miss == 0:
        txt = f"OK ({total})"
    else:
        txt = f"MANCANO {miss}/{total}"
    return {'Missing': miss, 'Total': total, 'Text': txt}

def invoke_photo_job(file_path, mode, src_root, out_root, log_cache=None):
    src_str = str(file_path)
    rel = src_str[len(src_root):].lstrip('/\\')
    dst = os.path.join(out_root, rel)
    
    f_stat = os.stat(src_str)
    f_size = f_stat.st_size
    row = {'File': rel, 'InMB': round(f_size / (1024*1024), 1), 'OutMB': None,
           'Saved': None, 'Quality': '-', 'SSIM': None, 'Meta': '-', 'Status': ''}

    cached_row = get_photo_log_cache_match(file_path, mode, src_root, out_root, log_cache)
    if cached_row is not None:
        return cached_row

    info = get_photo_info(src_str)
    if not info:
        row['Status'] = 'ERRORE: immagine non leggibile'
        return row

    q = int(cfg['PhotoQuality'])
    exists = os.path.exists(dst)
    encoded_now = False

    if mode == 'verify':
        if not exists:
            row['Status'] = 'MANCA OUTPUT'
            return row
    elif exists and not cfg['Overwrite']:
        row['Status'] = 'ESISTENTE'
    else:
        if info['Q'] > 0 and info['Q'] <= q:
            row['Status'] = f"GIA COMPRESSA (Q~{info['Q']})"
            row['Quality'] = info['Q']
            return row
            
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        print_color(f"   encode Q={q}  (sorgente Q~{info['Q']}, croma {info['Sampling']})", GRAY)
        if not invoke_photo_encode(src_str, dst, info, q):
            row['Status'] = 'ERRORE magick'
            return row
        encoded_now = True
        row['Quality'] = q

    if mode in ['full', 'verify'] and cfg['PhotoVerify']:
        print_color('   verifica SSIM + metadati ...', GRAY)
        v = measure_ssim(dst, src_str)
        tries = 0
        while encoded_now and cfg['AutoRetry'] and v is not None and v < float(cfg['PhotoSsim']) and tries < cfg['MaxRetries']:
            new_q = q + 3
            if new_q > 98:
                break
            print_color(f"   SSIM {v:.4f} < {cfg['PhotoSsim']}: riprovo con Q={new_q}", YELLOW)
            q = new_q
            if not invoke_photo_encode(src_str, dst, info, q):
                break
            row['Quality'] = q
            tries += 1
            v = measure_ssim(dst, src_str)
            
        row['SSIM'] = round(v, 4) if v is not None else None
        meta = test_photo_metadata(src_str, dst)
        row['Meta'] = meta['Text']
        
        if v is None:
            row['Status'] = 'SSIM non letto'
        elif v < float(cfg['PhotoSsim']):
            row['Status'] = 'SOTTO SOGLIA'
        elif meta['Missing'] > 0:
            row['Status'] = 'CONTROLLA METADATI'
        else:
            row['Status'] = 'OK'
    elif encoded_now:
        row['Status'] = 'COMPRESSO (non verificato)'
    elif mode == 'verify':
        row['Status'] = 'VERIFICA DISATTIVATA'

    if os.path.exists(dst):
        out_len = os.path.getsize(dst)
        row['OutMB'] = round(out_len / (1024*1024), 1)
        row['Saved'] = round((1 - out_len / f_size) * 100, 0)
        
        if encoded_now and out_len >= f_size:
            os.remove(dst)
            row['Status'] = 'SALTATO: output piu grande'
            row['OutMB'] = None
            row['Saved'] = None
        elif encoded_now and cfg['PreserveDates']:
            try:
                os.utime(dst, (f_stat.st_atime, f_stat.st_mtime))
            except Exception:
                pass
                
        if encoded_now and cfg['CopySidecars'] and os.path.exists(dst):
            copy_sidecars(src_str, os.path.dirname(dst))

    return row

# ----------------------------------------------------------------------------
#  AUDIO (musNav + OpusTags nativo: Opus / M4A / AAC / MP3)
# ----------------------------------------------------------------------------
RIFF_INFO_MAP = {
    'IART': 'ARTIST', 'INAM': 'TITLE', 'IPRD': 'ALBUM', 'ICRD': 'DATE', 'IGNR': 'GENRE',
    'ITRK': 'TRACKNUMBER', 'ICOP': 'COPYRIGHT', 'ICMT': 'COMMENT', 'ISFT': 'ENCODER',
    'IENG': 'ENGINEER', 'IWRI': 'WRITER', 'IMUS': 'COMPOSER', 'IALK': 'ALBUMARTIST',
    'ILNG': 'LANGUAGE', 'IBPM': 'BPM', 'IKEY': 'KEY'
}

VA_VALUES = {'various artists', 'various', 'va', 'v.a.', 'v/a', 'compilation', 'vari', 'artisti vari'}
INVALID_FS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

def normalize_tag_key(key):
    if not key:
        return ''
    return re.sub(r'[^a-z0-9]', '', str(key).lower())

def get_tag_value(tags, *candidates):
    if not tags:
        return None
    norm = {}
    for k, v in tags.items():
        if v is None:
            continue
        s = str(v).strip()
        if s:
            norm[normalize_tag_key(k)] = s
    for c in candidates:
        nc = normalize_tag_key(c)
        if nc in norm:
            return norm[nc]
    return None

def get_first_tag_value(raw):
    if not raw:
        return None
    parts = [p.strip() for p in re.split(r'[;\x00/]', str(raw)) if p.strip()]
    return parts[0] if parts else str(raw).strip()

def get_track_number(raw):
    if not raw:
        return None
    m = re.match(r'^\s*(\d+)', str(raw))
    if not m:
        return None
    try:
        n = int(m.group(1))
        return n if n > 0 else None
    except ValueError:
        return None

def sanitize_filename(name, fallback='Unknown'):
    s = (name or '').strip()
    s = INVALID_FS_CHARS.sub('_', s)
    s = re.sub(r'\s+', ' ', s).strip().rstrip('. ')
    if len(s) > 120:
        s = s[:120].rstrip('. ')
    if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$', s, re.IGNORECASE):
        s = f"_{s}"
    return s if s else fallback

def is_various_artists(album_artist, compilation):
    if compilation and str(compilation).strip().lower() in ('1', 'true', 'yes'):
        return True
    if album_artist and str(album_artist).strip().lower() in VA_VALUES:
        return True
    return False

def format_duration(seconds):
    if not seconds or seconds <= 0:
        return '0s'
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"

def format_sample_rate(sr):
    if not sr:
        return '? Hz'
    if sr % 1000 == 0:
        return f"{sr // 1000} kHz"
    return f"{sr / 1000:.1f} kHz"

def get_audio_info(path):
    p = Path(path)
    size = p.stat().st_size if p.exists() else 0
    info = {
        'Path': p,
        'Size': size,
        'Duration': 0.0,
        'Codec': p.suffix.lstrip('.').lower(),
        'SampleRate': 0,
        'Channels': 0,
        'BitsPerSample': 0,
        'BitRate': 0,
        'HasEmbeddedCover': False,
        'EmbeddedCoverCodec': None,
        'Title': None,
        'Artist': None,
        'Album': None,
        'AlbumArtist': None,
        'Track': None,
        'Disc': None,
        'DiscTotal': None,
        'Date': None,
        'Genre': None,
        'Compilation': False,
        'TagCount': 0
    }
    cmd = ['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
        data = json.loads(res.stdout) if res.stdout else {}
    except Exception:
        return info
    if not data:
        return info

    fmt = data.get('format') or {}
    try:
        info['Duration'] = float(fmt.get('duration') or 0.0)
    except (ValueError, TypeError):
        pass
    try:
        info['BitRate'] = int(fmt.get('bit_rate') or 0)
    except (ValueError, TypeError):
        pass

    tags = {}
    fmt_tags = fmt.get('tags') or {}
    for k, v in fmt_tags.items():
        tags[k] = v

    audio_stream = None
    for st in (data.get('streams') or []):
        st_type = st.get('codec_type')
        disp = st.get('disposition') or {}
        if st_type == 'audio' and audio_stream is None:
            audio_stream = st
            st_tags = st.get('tags') or {}
            for k, v in st_tags.items():
                if k not in tags:
                    tags[k] = v
        elif st_type == 'video':
            c_name = (st.get('codec_name') or '').lower()
            if disp.get('attached_pic') == 1 or c_name in ('mjpeg', 'png', 'webp', 'bmp'):
                info['HasEmbeddedCover'] = True
                info['EmbeddedCoverCodec'] = c_name

    if audio_stream:
        if audio_stream.get('codec_name'):
            info['Codec'] = str(audio_stream['codec_name']).lower()
        try:
            info['SampleRate'] = int(audio_stream.get('sample_rate') or 0)
        except (ValueError, TypeError):
            pass
        try:
            info['Channels'] = int(audio_stream.get('channels') or 0)
        except (ValueError, TypeError):
            pass
        bps = audio_stream.get('bits_per_raw_sample') or audio_stream.get('bits_per_sample') or 0
        try:
            info['BitsPerSample'] = int(bps)
        except (ValueError, TypeError):
            pass
        if not info['BitRate']:
            try:
                info['BitRate'] = int(audio_stream.get('bit_rate') or 0)
            except (ValueError, TypeError):
                pass

    try:
        if p.suffix.lower() in ('.flac', '.wav'):
            for c in get_source_comments(str(path)):
                if '=' in c:
                    ck, cv = c.split('=', 1)
                    ck = ck.strip()
                    cv = cv.strip()
                    if ck and cv and ck not in tags:
                        tags[ck] = cv
        if not info['HasEmbeddedCover'] and p.suffix.lower() in ('.flac', '.ogg', '.oga', '.opus'):
            if get_native_audio_picture(str(path)) is not None:
                info['HasEmbeddedCover'] = True
    except Exception:
        pass

    info['TagCount'] = len(tags)
    info['Title'] = get_tag_value(tags, 'title')
    info['Artist'] = get_first_tag_value(get_tag_value(tags, 'artist', 'performer', 'author'))
    info['Album'] = get_tag_value(tags, 'album')
    info['AlbumArtist'] = get_first_tag_value(get_tag_value(tags, 'albumartist', 'album_artist', 'album artist', 'band', 'ensemble'))
    info['Track'] = get_track_number(get_tag_value(tags, 'track', 'tracknumber', 'trkn'))
    disc_raw = get_tag_value(tags, 'disc', 'discnumber', 'disk', 'disknumber', 'tpos')
    if disc_raw:
        parts = str(disc_raw).split('/')
        if parts[0].strip():
            info['Disc'] = get_track_number(parts[0])
        if len(parts) > 1 and parts[1].strip():
            info['DiscTotal'] = get_track_number(parts[1])
    info['Date'] = get_tag_value(tags, 'date', 'year', 'originaldate', 'tdrc')
    info['Genre'] = get_tag_value(tags, 'genre')
    comp_raw = get_tag_value(tags, 'compilation', 'TCMP', 'cpil', 'itunescompilation')
    info['Compilation'] = is_various_artists(info['AlbumArtist'] or info['Artist'], comp_raw)
    return info

def artist_album_path(info, out_root, fallback_artist, fallback_album, multi_disc_albums, out_ext='.opus'):
    if info['Compilation']:
        folder_artist = 'Various Artists'
    else:
        raw_artist = info['AlbumArtist'] or info['Artist'] or fallback_artist
        folder_artist = sanitize_filename(raw_artist, fallback_artist)
    raw_album = info['Album'] or fallback_album
    folder_album = sanitize_filename(raw_album, fallback_album)

    album_key = (folder_artist.lower(), folder_album.lower())
    album_dir = Path(out_root) / folder_artist / folder_album
    if (info.get('DiscTotal') and info['DiscTotal'] > 1) or (album_key in multi_disc_albums):
        album_dir = album_dir / f"Disc {info['Disc'] or 1}"

    raw_title = info['Title'] or info['Path'].stem
    title = sanitize_filename(raw_title, info['Path'].stem)
    if info['Compilation']:
        t_artist = sanitize_filename(info['Artist'] or fallback_artist, fallback_artist)
        if info['Track']:
            fname = f"{info['Track']:02d} - {t_artist} - {title}{out_ext}"
        else:
            fname = f"{t_artist} - {title}{out_ext}"
    else:
        if info['Track']:
            fname = f"{info['Track']:02d} - {title}{out_ext}"
        else:
            fname = f"{title}{out_ext}"
    return album_dir / fname

def plan_audio_outputs(infos, src_root, out_root, layout, fallback_artist, fallback_album, out_ext='.opus', overwrite=False):
    disc_Tracker = {}
    multi_disc = set()
    for i in infos:
        fa = 'Various Artists' if i['Compilation'] else sanitize_filename(i['AlbumArtist'] or i['Artist'] or fallback_artist, fallback_artist)
        fl = sanitize_filename(i['Album'] or fallback_album, fallback_album)
        key = (fa.lower(), fl.lower())
        if i.get('DiscTotal') and i['DiscTotal'] > 1:
            multi_disc.add(key)
        if i['Disc']:
            disc_Tracker.setdefault(key, set()).add(i['Disc'])
    multi_disc |= {k for k, v in disc_Tracker.items() if len(v) > 1 or (len(v) == 1 and next(iter(v)) > 1)}

    used = set()
    plan = []
    src_root_str = str(src_root).rstrip('/\\')
    out_root_str = str(out_root).rstrip('/\\')
    for i in infos:
        src_path = i['Path']
        if is_under(str(src_path), out_root_str):
            plan.append({'Info': i, 'Dst': src_path, 'Skip': True, 'Reason': 'ESISTENTE'})
            continue
        if out_ext.lower() == '.opus' and src_path.suffix.lower() == '.opus':
            plan.append({'Info': i, 'Dst': src_path, 'Skip': True, 'Reason': 'GIA OPUS'})
            continue

        if layout == 'mirror':
            src_str = str(src_path)
            rel = src_str[len(src_root_str):].lstrip('/\\')
            dst = (Path(out_root) / rel).with_suffix(out_ext)
        else:
            dst = artist_album_path(i, out_root, fallback_artist, fallback_album, multi_disc, out_ext)

        if dst.exists() and not overwrite:
            plan.append({'Info': i, 'Dst': dst, 'Skip': True, 'Reason': 'ESISTENTE'})
            continue

        candidate = dst
        n = 2
        while str(candidate).lower() in used:
            candidate = dst.with_name(f"{dst.stem} ({n}){dst.suffix}")
            n += 1
        used.add(str(candidate).lower())
        plan.append({'Info': i, 'Dst': candidate, 'Skip': False, 'Reason': ''})
    return plan

def find_folder_cover(folder):
    p = Path(folder)
    if not p.is_dir():
        return None
    try:
        entries = {f.name.lower(): f for f in p.iterdir() if f.is_file()}
    except Exception:
        return None
    for name in cfg['OpusCoverNames']:
        for ext in cfg['OpusCoverExts']:
            hit = entries.get(f"{name.lower()}{ext.lower()}")
            if hit:
                return hit
    return None

def write_folder_cover(dst_dir, embedded_src, folder_img):
    os.makedirs(dst_dir, exist_ok=True)
    target = os.path.join(dst_dir, 'cover.jpeg')
    if os.path.exists(target) and not cfg['Overwrite']:
        return 'presente'
    if embedded_src is not None:
        codec = embedded_src.get('EmbeddedCoverCodec')
        stream_args = ['-c:v', 'copy'] if codec in ('mjpeg', 'jpeg') else ['-c:v', 'mjpeg', '-q:v', '2']
        cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
               '-i', str(embedded_src['Path']), '-map', '0:v:0', '-frames:v', '1'] + stream_args + [target]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0 and os.path.exists(target) and os.path.getsize(target) > 0:
                return 'estratta'
        except Exception:
            pass
        if extract_native_audio_cover(str(embedded_src['Path']), dst_dir):
            return 'estratta'
    if folder_img is not None and os.path.isfile(str(folder_img)):
        ext = Path(folder_img).suffix.lower()
        if ext in ('.jpg', '.jpeg'):
            try:
                shutil.copy2(str(folder_img), target)
                return 'copiata'
            except Exception:
                return '-'
        cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
               '-i', str(folder_img), '-frames:v', '1', '-c:v', 'mjpeg', '-q:v', '2', target]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0 and os.path.exists(target) and os.path.getsize(target) > 0:
                return 'convertita'
        except Exception:
            pass
    return '-'

def get_image_magic_ext(data):
    if not data or len(data) < 4:
        return None
    if data[:3] == b'\xff\xd8\xff':
        return '.jpg'
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return '.png'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return '.gif'
    if data[:2] == b'BM':
        return '.bmp'
    return None

def parse_flac_picture_block(block):
    if not block or len(block) < 32:
        return None
    o = 0
    pic_type, mime_len = struct.unpack('>II', block[o:o+8])
    o += 8
    if o + mime_len + 4 > len(block):
        return None
    mime = block[o:o+mime_len].decode('ascii', errors='ignore').strip().lower()
    o += mime_len
    if mime == '-->':
        return None
    desc_len = struct.unpack('>I', block[o:o+4])[0]
    o += 4
    if o + desc_len + 20 > len(block):
        return None
    o += desc_len + 16
    data_len = struct.unpack('>I', block[o:o+4])[0]
    o += 4
    if data_len <= 0 or o + data_len > len(block):
        return None
    img = bytes(block[o:o+data_len])
    ext = get_image_magic_ext(img)
    if not ext:
        ext = {
            'image/jpeg': '.jpg', 'image/jpg': '.jpg',
            'image/png': '.png', 'image/webp': '.webp',
            'image/gif': '.gif', 'image/bmp': '.bmp',
        }.get(mime)
    if not ext:
        return None
    return {'PicType': pic_type, 'Ext': ext, 'Bytes': img}

def parse_vorbis_comment_list(buf, offset=0):
    comments = []
    if not buf or offset + 4 > len(buf):
        return comments
    o = offset
    vlen = struct.unpack('<I', buf[o:o+4])[0]
    o += 4
    if o + vlen + 4 > len(buf):
        return comments
    o += vlen
    n = struct.unpack('<I', buf[o:o+4])[0]
    o += 4
    for _ in range(n):
        if o + 4 > len(buf):
            break
        clen = struct.unpack('<I', buf[o:o+4])[0]
        o += 4
        if o + clen > len(buf):
            break
        comments.append(bytes(buf[o:o+clen]).decode('utf-8', errors='replace'))
        o += clen
    return comments

def _read_exact(f, count):
    data = f.read(count)
    return data if len(data) == count else None

def read_flac_metadata(path, include_pictures=False):
    comments = []
    pictures = []
    try:
        with open(path, 'rb') as f:
            if _read_exact(f, 4) != b'fLaC':
                return comments, pictures
            last = False
            blocks = 0
            while not last and blocks < 256:
                blocks += 1
                hdr = _read_exact(f, 4)
                if not hdr:
                    break
                h = hdr[0]
                last = bool(h & 0x80)
                btype = h & 0x7F
                length = (hdr[1] << 16) | (hdr[2] << 8) | hdr[3]
                if btype == 4 and length <= 33554432:
                    body = _read_exact(f, length)
                    if body is None:
                        break
                    comments.extend(parse_vorbis_comment_list(body, 0))
                elif include_pictures and btype == 6 and length <= 33554432:
                    body = _read_exact(f, length)
                    if body is None:
                        break
                    pic = parse_flac_picture_block(body)
                    if pic:
                        pictures.append(pic)
                else:
                    if length > 0:
                        f.seek(length, 1)
    except Exception:
        pass
    return comments, pictures

def get_flac_comments(path):
    comments, _ = read_flac_metadata(path, include_pictures=False)
    return comments

def get_ogg_comments(path):
    try:
        with open(path, 'rb') as f:
            pkt = bytearray()
            pages = 0
            while pages < 64 and f.tell() < 8388608:
                pages += 1
                hdr = _read_exact(f, 27)
                if not hdr or hdr[:4] != b'OggS':
                    break
                nseg = hdr[26]
                seg = _read_exact(f, nseg) if nseg > 0 else b''
                if seg is None:
                    break
                body_len = sum(seg)
                body = _read_exact(f, body_len) if body_len > 0 else b''
                if body is None:
                    break
                bo = 0
                for sl in seg:
                    pkt.extend(body[bo:bo+sl])
                    bo += sl
                    if sl < 255:
                        if pkt[:8] == b'OpusTags':
                            return parse_vorbis_comment_list(pkt, 8)
                        if pkt[:7] == b'\x03vorbis':
                            return parse_vorbis_comment_list(pkt, 7)
                        pkt.clear()
    except Exception:
        pass
    return []

def get_native_audio_picture(path):
    ext = Path(path).suffix.lower()
    cands = []
    comments = []
    if ext == '.flac':
        comments, pics = read_flac_metadata(path, include_pictures=True)
        cands.extend(pics)
    elif ext in ('.ogg', '.oga', '.opus'):
        comments = get_ogg_comments(path)
    for c in comments:
        if '=' not in c:
            continue
        k, v = c.split('=', 1)
        ku = k.strip().upper()
        if ku not in ('METADATA_BLOCK_PICTURE', 'COVERART'):
            continue
        b64 = re.sub(r'\s+', '', v)
        if not b64:
            continue
        try:
            raw = base64.b64decode(b64)
            if ku == 'METADATA_BLOCK_PICTURE':
                p = parse_flac_picture_block(raw)
                if p:
                    cands.append(p)
            else:
                iext = get_image_magic_ext(raw)
                if iext:
                    cands.append({'PicType': 3, 'Ext': iext, 'Bytes': raw})
        except Exception:
            pass
    for p in cands:
        if p['PicType'] == 3:
            return p
    return cands[0] if cands else None

def get_riff_info_comments(path):
    comments = []
    try:
        with open(path, 'rb') as f:
            b = f.read()
        if len(b) < 12 or b[:4] != b'RIFF':
            return []
        pos = 12
        while pos + 8 <= len(b):
            cid = b[pos:pos+4].decode('ascii', errors='ignore')
            size = struct.unpack('<I', b[pos+4:pos+8])[0]
            pos += 8
            if cid == 'LIST' and pos + 4 <= len(b) and b[pos:pos+4] == b'INFO':
                o = pos + 4
                lim = min(pos + size, len(b))
                while o + 8 <= lim:
                    sid = b[o:o+4].decode('ascii', errors='ignore')
                    ssize = struct.unpack('<I', b[o+4:o+8])[0]
                    o += 8
                    if o + ssize > len(b): break
                    val = b[o:o+ssize].decode('utf-8', errors='replace').rstrip('\x00')
                    key = RIFF_INFO_MAP.get(sid, sid.strip())
                    if val:
                        comments.append(f"{key}={val}")
                    o += ssize
                    if ssize % 2 == 1: o += 1
            if size < 0: break
            pos += size
            if size % 2 == 1: pos += 1
    except Exception:
        pass
    return comments

def get_ffprobe_comments(path):
    cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format_tags:stream_tags', '-of', 'json', path]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
        o = json.loads(res.stdout)
        seen = set()
        out = []
        tags = o.get('format', {}).get('tags', {}) or {}
        for k, v in tags.items():
            seen.add(k.upper())
            out.append(f"{k}={v}")
        for st in (o.get('streams') or []):
            for k, v in (st.get('tags') or {}).items():
                if k.upper() not in seen:
                    seen.add(k.upper())
                    out.append(f"{k}={v}")
        return out
    except Exception:
        return []

def get_source_comments(path):
    p = Path(path)
    ext = p.suffix.lower()
    c = []
    if ext == '.flac':
        c = get_flac_comments(path)
    elif ext == '.wav':
        c = get_riff_info_comments(path)
    if not c:
        c = get_ffprobe_comments(path)
    return c

def get_opus_comments(comments):
    out = []
    for c in comments:
        if '=' not in c: continue
        key, val = c.split('=', 1)
        if key.strip().upper() in ('METADATA_BLOCK_PICTURE', 'COVERART', 'COVERARTMIME'):
            continue
        if key.upper() == 'ARTIST' and ';' in val:
            for a in val.split(';'):
                a = a.strip()
                if a: out.append(f"{key}={a}")
        else:
            out.append(c)
    return out

def new_opus_tags_packet(vendor_bytes, comments):
    data = bytearray()
    data.extend(b'OpusTags')
    data.extend(struct.pack('<I', len(vendor_bytes)))
    data.extend(vendor_bytes)
    data.extend(struct.pack('<I', len(comments)))
    for c in comments:
        cb = c.encode('utf-8')
        data.extend(struct.pack('<I', len(cb)))
        data.extend(cb)
    return bytes(data)

def get_ogg_crc32(data, start, count):
    crc = 0
    high_bit = 0x80000000
    poly = 0x04C11DB7
    end = start + count
    for i in range(start, end):
        crc = ((crc ^ (data[i] << 24)) & 0xFFFFFFFF)
        for _ in range(8):
            if crc & high_bit:
                crc = (((crc << 1) & 0xFFFFFFFF) ^ poly)
            else:
                crc = ((crc << 1) & 0xFFFFFFFF)
    return crc

def read_ogg_pages(b):
    pages = []
    pos = 0
    while pos + 27 <= len(b):
        if b[pos:pos+4] != b'OggS':
            break
        nseg = b[pos+26]
        if pos + 27 + nseg > len(b): break
        seg = list(b[pos+27 : pos+27+nseg])
        body_len = sum(seg)
        page_len = 27 + nseg + body_len
        if pos + page_len > len(b): break
        
        header_type = b[pos+5]
        serial = struct.unpack('<I', b[pos+14:pos+18])[0]
        seq = struct.unpack('<I', b[pos+18:pos+22])[0]
        pages.append({
            'offset': pos, 'page_length': page_len, 'header_type': header_type,
            'serial': serial, 'seq': seq, 'num_segments': nseg,
            'seg_table': seg, 'body_offset': pos + 27 + nseg, 'body_length': body_len
        })
        pos += page_len
    return pages

def get_opus_tags_info(b, pages, idx):
    buf = bytearray()
    p = idx
    done = False
    while not done and p < len(pages):
        pg = pages[p]
        bo = pg['body_offset']
        for v in pg['seg_table']:
            buf.extend(b[bo : bo+v])
            bo += v
            if v < 255:
                done = True
                break
        p += 1
    vlen = 0
    if len(buf) >= 12:
        vlen = struct.unpack('<I', buf[8:12])[0]
    if vlen < 0 or vlen + 12 > len(buf):
        vlen = 0
    vendor = buf[12 : 12+vlen]
    return {'vendor': bytes(vendor), 'page_count': p - idx}

def new_ogg_page_bytes(header_type, serial, seq, seg, body):
    page = bytearray(27 + len(seg) + len(body))
    page[0:5] = b'OggS\x00'
    page[5] = header_type
    page[14:18] = struct.pack('<I', serial)
    page[18:22] = struct.pack('<I', seq)
    page[26] = len(seg)
    page[27 : 27+len(seg)] = bytes(seg)
    page[27+len(seg) : ] = bytes(body)
    crc = get_ogg_crc32(page, 0, len(page))
    page[22:26] = struct.pack('<I', crc)
    return bytes(page)

def set_opus_tags(path, comments):
    try:
        with open(path, 'rb') as f:
            b = f.read()
        pages = read_ogg_pages(b)
        idx = -1
        for i, pg in enumerate(pages):
            if pg['body_length'] >= 8 and b[pg['body_offset'] : pg['body_offset']+8] == b'OpusTags':
                idx = i
                break
        if idx < 0: return False

        info = get_opus_tags_info(b, pages, idx)
        packet = new_opus_tags_packet(info['vendor'], comments)

        lace = []
        rem = len(packet)
        while rem >= 255:
            lace.append(255)
            rem -= 255
        lace.append(rem)

        new_pages = []
        seq = pages[idx]['seq']
        off = 0
        i2 = 0
        first = True
        while i2 < len(lace):
            cnt = min(255, len(lace) - i2)
            seg = lace[i2 : i2+cnt]
            body_len = sum(seg)
            body = packet[off : off+body_len]
            ht = 0 if first else 1
            new_pages.append(new_ogg_page_bytes(ht, pages[idx]['serial'], seq, seg, body))
            off += body_len
            i2 += cnt
            seq += 1
            first = False

        delta = len(new_pages) - info['page_count']
        out_bytes = bytearray()
        i = 0
        while i < len(pages):
            if i == idx:
                for np in new_pages:
                    out_bytes.extend(np)
                i += info['page_count']
                continue
            pg = pages[i]
            if i > idx and delta != 0:
                copy = bytearray(b[pg['offset'] : pg['offset']+pg['page_length']])
                struct.pack_into('<I', copy, 18, pg['seq'] + delta)
                copy[22:26] = b'\x00\x00\x00\x00'
                crc = get_ogg_crc32(copy, 0, len(copy))
                struct.pack_into('<I', copy, 22, crc)
                out_bytes.extend(copy)
            else:
                out_bytes.extend(b[pg['offset'] : pg['offset']+pg['page_length']])
            i += 1

        with open(path, 'wb') as f:
            f.write(out_bytes)
        return True
    except Exception:
        return False

def save_extracted_cover_bytes(img_bytes, ext, out_dir):
    if not img_bytes:
        return None
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, 'cover.jpeg')
    if ext == '.jpg':
        with open(dst, 'wb') as f:
            f.write(img_bytes)
        if os.path.exists(dst) and os.path.getsize(dst) > 0:
            return dst
        return None
    tmp_img = f"{dst}.tmp{ext}"
    try:
        with open(tmp_img, 'wb') as f:
            f.write(img_bytes)
        res = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                              '-i', tmp_img, '-frames:v', '1', '-c:v', 'mjpeg', '-q:v', '2', dst],
                             capture_output=True, text=True)
        if res.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
            return dst
        dst_copy = os.path.join(out_dir, 'cover' + ext)
        with open(dst_copy, 'wb') as f:
            f.write(img_bytes)
        if os.path.exists(dst_copy) and os.path.getsize(dst_copy) > 0:
            return dst_copy
    except Exception:
        pass
    finally:
        if os.path.exists(tmp_img):
            try: os.remove(tmp_img)
            except Exception: pass
    return None

def extract_native_audio_cover(src, out_dir):
    pic = get_native_audio_picture(src)
    if pic:
        return save_extracted_cover_bytes(pic['Bytes'], pic['Ext'], out_dir)
    return None

def extract_audio_cover(src, out_dir):
    dst = os.path.join(out_dir, 'cover.jpeg')
    cmd = ['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream=codec_name', '-of', 'json', src]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True)
        o = json.loads(res.stdout) if res.stdout else {}
        if o and o.get('streams'):
            codec = (o['streams'][0].get('codec_name') or '').lower()
            stream_args = ['-c:v', 'copy'] if codec in ('mjpeg', 'jpeg') else ['-c:v', 'mjpeg', '-q:v', '2']
            r = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                                '-i', src, '-map', '0:v:0', '-frames:v', '1'] + stream_args + [dst],
                               capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
                return dst
            r2 = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                                 '-i', src, '-map', '0:v:0', '-frames:v', '1', '-c:v', 'mjpeg', '-q:v', '2', dst],
                                capture_output=True, text=True)
            if r2.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
                return dst
    except Exception:
        pass
    return extract_native_audio_cover(src, out_dir)

def test_cover_present(dir_path):
    if os.path.exists(os.path.join(dir_path, 'cover.jpeg')) or os.path.exists(os.path.join(dir_path, 'cover.jpg')) or os.path.exists(os.path.join(dir_path, 'cover.png')):
        return True
    for n in cfg['OpusCoverNames']:
        for e in cfg['OpusCoverExts']:
            if os.path.exists(os.path.join(dir_path, n + e)):
                return True
    return False

def set_audio_cover(file_path, dst, info=None):
    out_dir = os.path.dirname(dst)
    if test_cover_present(out_dir) and not cfg['Overwrite']:
        return 'presente'
    p = Path(file_path)
    folder_img = find_folder_cover(p.parent)
    emb_info = info if (info and info.get('HasEmbeddedCover')) else None
    if emb_info or folder_img:
        return write_folder_cover(out_dir, emb_info, folder_img)
    if extract_audio_cover(str(file_path), out_dir):
        return 'estratta'
    return '-'

def run_ffmpeg_audio_filtered(ff_args):
    proc = subprocess.Popen(ff_args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    acc = bytearray()
    skip_next_lf = False
    wrote_cr = False
    err_fd = proc.stderr.fileno()
    out_buf = getattr(sys.stderr, 'buffer', None)
    try:
        while True:
            chunk = os.read(err_fd, 4096)
            if not chunk:
                break
            for b in chunk:
                if b in (10, 13):
                    if acc:
                        line = bytes(acc).decode('utf-8', errors='replace')
                        acc.clear()
                        if 'Could not read mimetype from an attached picture.' in line:
                            skip_next_lf = (b == 13)
                            wrote_cr = False
                        else:
                            payload = (line + chr(b)).encode('utf-8', errors='replace')
                            if out_buf is not None:
                                out_buf.write(payload)
                                out_buf.flush()
                            else:
                                sys.stderr.write(line + chr(b))
                                sys.stderr.flush()
                            skip_next_lf = False
                            wrote_cr = (b == 13)
                    elif b == 10:
                        if skip_next_lf:
                            skip_next_lf = False
                        else:
                            if out_buf is not None:
                                out_buf.write(b'\n')
                                out_buf.flush()
                            else:
                                sys.stderr.write('\n')
                                sys.stderr.flush()
                            wrote_cr = False
                    elif not skip_next_lf:
                        if out_buf is not None:
                            out_buf.write(b'\r')
                            out_buf.flush()
                        else:
                            sys.stderr.write('\r')
                            sys.stderr.flush()
                        wrote_cr = True
                else:
                    skip_next_lf = False
                    acc.append(b)
        if acc:
            line = bytes(acc).decode('utf-8', errors='replace')
            if 'Could not read mimetype from an attached picture.' not in line:
                payload = (line + '\n').encode('utf-8', errors='replace')
                if out_buf is not None:
                    out_buf.write(payload)
                    out_buf.flush()
                else:
                    sys.stderr.write(line + '\n')
                    sys.stderr.flush()
        elif wrote_cr:
            if out_buf is not None:
                out_buf.write(b'\n')
                out_buf.flush()
            else:
                sys.stderr.write('\n')
                sys.stderr.flush()
    finally:
        proc.stderr.close()
    return proc.wait()

def invoke_audio_job(file_path, src_root, out_root, dst_path=None, info=None, skip=False, skip_reason=''):
    src_str = str(file_path)
    rel = src_str[len(src_root):].lstrip('/\\')
    spec = get_audio_format_spec(cfg.get('AudioFormat', 'opus'))
    dst = str(dst_path) if dst_path else os.path.join(out_root, str(Path(rel).with_suffix(spec['Ext'])))
    out_rel = dst[len(out_root):].lstrip('/\\') if dst.startswith(out_root) else os.path.basename(dst)
    display_file = f"{rel} -> {out_rel}" if (cfg.get('AudioLayout') == 'artist_album' and not skip) else rel

    f_stat = os.stat(src_str)
    f_size = f_stat.st_size
    row = {'File': display_file, 'InMB': round(f_size / (1024*1024), 1), 'OutMB': None,
           'Saved': None, 'Formato': spec['Key'].upper(), 'Bitrate': cfg['OpusBitrate'], 'Tags': '-', 'Cover': '-', 'Status': '',
           '_SrcPath': src_str, '_DstPath': dst}

    if skip:
        row['Status'] = skip_reason if skip_reason else 'ESISTENTE'
        return row

    if os.path.exists(dst) and not cfg['Overwrite']:
        row['Status'] = 'ESISTENTE'
        return row

    os.makedirs(os.path.dirname(dst), exist_ok=True)
    comments = get_opus_comments(get_source_comments(src_str))

    part = dst + ".part"
    if spec['Key'] == 'opus':
        ff_args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-stats', '-y', '-i', src_str,
                   '-map', '0:a:0', '-vn', '-map_metadata', '0', '-map_metadata:s:a', '0:s:a',
                   '-c:a', 'libopus', '-b:a', f"{cfg['OpusBitrate']}k", '-vbr', 'on',
                   '-application', 'audio', '-f', 'opus', part]
    elif spec['Key'] == 'm4a':
        ff_args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-stats', '-y', '-i', src_str,
                   '-map', '0:a:0', '-vn', '-map_metadata', '0', '-map_metadata:s:a', '0:s:a',
                   '-c:a', 'aac', '-b:a', f"{cfg['OpusBitrate']}k", '-movflags', '+faststart', '-f', 'ipod', part]
    elif spec['Key'] == 'aac':
        ff_args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-stats', '-y', '-i', src_str,
                   '-map', '0:a:0', '-vn', '-map_metadata', '0', '-map_metadata:s:a', '0:s:a',
                   '-c:a', 'aac', '-b:a', f"{cfg['OpusBitrate']}k", '-write_id3v2', '1', '-f', 'adts', part]
    else:
        ff_args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-stats', '-y', '-i', src_str,
                   '-map', '0:a:0', '-vn', '-map_metadata', '0', '-map_metadata:s:a', '0:s:a',
                   '-c:a', 'libmp3lame', '-b:a', f"{cfg['OpusBitrate']}k", '-id3v2_version', '3', '-f', 'mp3', part]

    try:
        print_color(f"   encode {spec['Label']} {cfg['OpusBitrate']}k ...", GRAY)
        rc = run_ffmpeg_audio_filtered(ff_args)
        if rc != 0 or not os.path.exists(part):
            row['Status'] = 'ERRORE ffmpeg'
            return row
        if spec['Key'] == 'opus':
            try:
                if set_opus_tags(part, comments):
                    row['Tags'] = len(comments)
                else:
                    row['Tags'] = len(comments) if comments else 'ffmpeg'
            except Exception:
                row['Tags'] = 'ffmpeg'
        else:
            row['Tags'] = len(comments) if comments else (info['TagCount'] if info else 'copiati')
        os.replace(part, dst)
    finally:
        if os.path.exists(part):
            try: os.remove(part)
            except Exception: pass

    if cfg['OpusCover']:
        row['Cover'] = set_audio_cover(src_str, dst, info=info)

    if os.path.exists(dst):
        out_len = os.path.getsize(dst)
        row['OutMB'] = round(out_len / (1024*1024), 1)
        row['Saved'] = round((1 - out_len / f_size) * 100, 0) if f_size > 0 else 0
        row['Status'] = 'OK'
        if cfg['PreserveDates']:
            try: os.utime(dst, (f_stat.st_atime, f_stat.st_mtime))
            except Exception: pass

    return row

def write_audio_summary(infos, src_root):
    if not infos:
        return
    total_bytes = sum(i['Size'] for i in infos)
    total_dur = sum(i['Duration'] for i in infos)
    by_codec = {}
    srs = {}
    tagged = 0
    with_artist_album = 0
    embedded_covers = 0
    folders_with_audio = set()
    artists = set()
    albums = set()
    compilations = 0

    for i in infos:
        k = (i['Codec'] or '?').upper()
        if i['BitsPerSample']:
            k = f"{k} {i['BitsPerSample']}b"
        by_codec[k] = by_codec.get(k, 0) + 1
        if i['SampleRate']:
            sr_txt = format_sample_rate(i['SampleRate'])
            srs[sr_txt] = srs.get(sr_txt, 0) + 1
        if i['Title'] or i['Artist'] or i['Album']:
            tagged += 1
        if (i['Artist'] or i['AlbumArtist']) and i['Album']:
            with_artist_album += 1
        if i['HasEmbeddedCover']:
            embedded_covers += 1
        if i['Compilation']:
            compilations += 1
        folders_with_audio.add(str(i['Path'].parent))
        eff_artist = 'Various Artists' if i['Compilation'] else (i['AlbumArtist'] or i['Artist'])
        if eff_artist:
            artists.add(eff_artist.lower())
        if i['Album']:
            albums.add(((eff_artist or '').lower(), i['Album'].lower()))

    folder_covers = sum(1 for fld in folders_with_audio if find_folder_cover(fld) is not None)
    codec_str = ', '.join(f"{v} {k}" for k, v in sorted(by_codec.items(), key=lambda x: -x[1]))
    sr_str = ', '.join(f"{v}x {k}" for k, v in sorted(srs.items(), key=lambda x: -x[1])) or 'n/d'
    total_mb = round(total_bytes / (1024*1024), 1)
    comp_note = f" ({compilations} tracce compilation -> Various Artists)" if compilations else ''

    write_box_line(f"  Tracce / Durata   : {len(infos)} tracce ({total_mb} MB) • {format_duration(total_dur)}")
    write_box_line(f"  Sorgenti          : {codec_str}", color=GRAY)
    write_box_line(f"  Sample rate       : {sr_str}", color=GRAY)
    write_box_line(f"  Tag               : {tagged}/{len(infos)} con tag, {with_artist_album}/{len(infos)} con Artista+Album", color=GRAY)
    write_box_line(f"   Libreria         : ~{len(artists)} artisti, ~{len(albums)} album{comp_note}", color=GRAY)
    write_box_line(f"  Copertine         : {embedded_covers} incorporate, {folder_covers}/{len(folders_with_audio)} cartelle con immagine", color=GRAY)

def write_audio_dry_run_preview(plan, src_root, out_root, limit=12):
    pad = get_box_pad(BOX_WIDTH)
    active = [p for p in plan if not p.get('Skip')]
    skipped = len(plan) - len(active)
    print()
    skip_note = f"  [saltati: {skipped}]" if skipped > 0 else ""
    print_color(f"{pad}Anteprima mapping ({min(limit, len(active))} di {len(active)} da convertire){skip_note}:", CYAN)
    src_root_str = str(src_root).rstrip('/\\')
    out_root_str = str(out_root).rstrip('/\\')
    for item in active[:limit]:
        info = item['Info']
        dst = item['Dst']
        s_str = str(info['Path'])
        d_str = str(dst)
        rel_src = s_str[len(src_root_str):].lstrip('/\\') if s_str.startswith(src_root_str) else info['Path'].name
        rel_dst = d_str[len(out_root_str):].lstrip('/\\') if d_str.startswith(out_root_str) else dst.name
        print_color(f"{pad}  {rel_src}", GRAY)
        print_color(f"{pad}    -> {rel_dst}", GREEN)
    if len(active) > limit:
        print_color(f"{pad}  ... e altri {len(active) - limit} file", GRAY)

def read_audio_fallbacks(infos):
    missing_artist = sum(1 for i in infos if not (i['AlbumArtist'] or i['Artist'] or i['Compilation']))
    missing_album = sum(1 for i in infos if not i['Album'])
    fb_artist = cfg.get('AudioFallbackArtist') or 'Unknown'
    fb_album = cfg.get('AudioFallbackAlbum') or 'Unknown'
    if missing_artist > 0:
        pad = get_box_pad(BOX_WIDTH)
        print_color(f"\n{pad}! {missing_artist} tracce senza tag Artista.", YELLOW)
        fb_artist = sanitize_filename(read_default(f"{pad}Cartella Artista di fallback", fb_artist), 'Unknown')
        cfg['AudioFallbackArtist'] = fb_artist
    if missing_album > 0:
        pad = get_box_pad(BOX_WIDTH)
        print_color(f"\n{pad}! {missing_album} tracce senza tag Album.", YELLOW)
        fb_album = sanitize_filename(read_default(f"{pad}Cartella Album di fallback", fb_album), 'Unknown')
        cfg['AudioFallbackAlbum'] = fb_album
    return fb_artist, fb_album

def invoke_audio_quick_options(audio_infos=None):
    pad = get_box_pad(BOX_WIDTH)
    print()
    print_color(f"{pad}--- Opzioni rapide Audio (musNav) ---", CYAN)
    prev_fmt = cfg['AudioFormat']
    fmt = read_default(f"{pad}Formato output (opus / m4a / aac / mp3)", cfg['AudioFormat']).lower()
    if fmt in ('opus', 'm4a', 'aac', 'mp3'):
        cfg['AudioFormat'] = fmt
    spec = get_audio_format_spec(cfg['AudioFormat'])
    def_br = spec['DefaultBitrate'] if (cfg['AudioFormat'] != prev_fmt and int(cfg['OpusBitrate']) not in spec['Bitrates']) else int(cfg['OpusBitrate'])
    cfg['OpusBitrate'] = read_int_range(f"{pad}Bitrate audio kb/s ({'/'.join(str(b) for b in spec['Bitrates'])})", def_br, 32, 512)
    lay_def = '2' if cfg.get('AudioLayout') == 'artist_album' else '1'
    lay = read_default(f"{pad}Organizzazione: 1=Specchia cartelle (mirror), 2=Aggrega per Artista/Album", lay_def)
    cfg['AudioLayout'] = 'artist_album' if lay == '2' or lay.lower() == 'artist_album' else 'mirror'
    cur_sub = cfg['AudioOutDir'] if cfg.get('AudioOutDir') else spec['DefaultDir']
    sub = read_default(f"{pad}Sottocartella/percorso output", cur_sub)
    cfg['AudioOutDir'] = '' if sub == spec['DefaultDir'] else sub
    cov_def = 's' if cfg['OpusCover'] else 'n'
    cov_ans = read_default(f"{pad}Estrarre/copiare cover.jpeg in ogni cartella album? (s/n)", cov_def)
    cfg['OpusCover'] = cov_ans.lower().startswith(('s', 'y'))
    del_def = 's' if cfg['DeleteOriginals'] else 'n'
    del_ans = read_default(f"{pad}Eliminare i file originali convertiti con successo? (s/n)", del_def)
    cfg['DeleteOriginals'] = del_ans.lower().startswith(('s', 'y'))
    if cfg['AudioLayout'] == 'artist_album' and audio_infos:
        read_audio_fallbacks(audio_infos)
    save_config()

# ----------------------------------------------------------------------------
#  BATCH
# ----------------------------------------------------------------------------
def test_source():
    if not cfg['SourceDir'] or not os.path.isdir(cfg['SourceDir']):
        print_color('Nessuna cartella valida selezionata: usa prima [1].', YELLOW)
        wait_enter()
        return False
    return True

def start_batch(mode, kind='video'):
    if not test_source(): return
    is_photo = (kind == 'photo')
    is_audio = (kind == 'audio')
    enc = None

    if is_photo:
        if not magick_exe:
            print_color("ImageMagick non trovato: installalo e riavvia il terminale.", RED)
            wait_enter(); return
        if mode == 'verify' and not magick_ssim:
            print_color('Questa build di ImageMagick non ha la metrica SSIM: verifica non disponibile.', RED)
            wait_enter(); return
    elif is_audio:
        if not has_ffmpeg:
            print_color('ffmpeg/ffprobe non trovati nel PATH: conversione audio non disponibile.', RED)
            wait_enter(); return
        if not test_audio_encoder_available(cfg['AudioFormat']):
            spec_err = get_audio_format_spec(cfg['AudioFormat'])
            print_color(f"Questa build di ffmpeg non include l'encoder {spec_err['Codec']} ({spec_err['Label']}).", RED)
            wait_enter(); return
    else:
        if not has_ffmpeg:
            print_color('ffmpeg/ffprobe non trovati nel PATH: funzioni video non disponibili.', RED)
            wait_enter(); return
        lut_check = get_active_lut_path()
        if (mode == 'master' or lut_check) and not has_lut3d:
            print_color('Questa build di ffmpeg non include il filtro lut3d: impossibile applicare LUT.', RED)
            wait_enter(); return
        if mode != 'verify':
            enc = resolve_encoder()
            if not enc:
                print_color('Nessun encoder disponibile con la scelta attuale (vedi [6] Impostazioni).', RED)
                wait_enter(); return
        if mode == 'master' and not lut_check:
            print_color('Nessuna LUT 3D (.cube) attiva: seleziona o attiva una LUT prima di procedere.', YELLOW)
            time.sleep(0.9)
            select_lut()
            lut_check = get_active_lut_path()
            if not lut_check:
                return
        if mode in ('full', 'verify') and not has_vmaf:
            print_color('Il tuo ffmpeg non include libvmaf: verifica non disponibile.', RED)
            wait_enter(); return

    files = get_media_files(kind)
    if not files:
        kind_label = 'JPEG' if is_photo else ('audio supportato' if is_audio else 'video')
        print_color(f"Nessun file {kind_label} trovato.", YELLOW)
        wait_enter(); return

    src_root = cfg['SourceDir'].rstrip('/\\')
    total_mb = round(sum(f.stat().st_size for f in files) / (1024*1024), 1)

    audio_infos = []
    audio_plan = []
    fallbacks_asked = False
    use_log_cache = True
    log_cache = {}
    if is_audio:
        pad = get_box_pad(BOX_WIDTH)
        print_color(f"\n{pad}Analisi tag e flussi di {len(files)} file audio in corso...", GRAY)
        audio_infos = [get_audio_info(str(f)) for f in files]

    while True:
        out_root = get_opus_dir() if is_audio else (get_master_out_dir() if mode == 'master' else get_out_dir())
        audio_spec = get_audio_format_spec(cfg['AudioFormat']) if is_audio else None
        cache_hit_count = 0
        if is_audio:
            fb_artist = cfg.get('AudioFallbackArtist') or 'Unknown'
            fb_album = cfg.get('AudioFallbackAlbum') or 'Unknown'
            audio_plan = plan_audio_outputs(audio_infos, src_root, out_root, cfg['AudioLayout'], fb_artist, fb_album, audio_spec['Ext'], cfg['Overwrite'])
        elif not cfg['Overwrite']:
            log_cache = load_batch_log_cache(out_root, kind)
            if log_cache:
                for f in files:
                    m = (get_photo_log_cache_match(f, mode, src_root, out_root, log_cache)
                         if is_photo else get_video_log_cache_match(f, mode, enc, src_root, out_root, log_cache))
                    if m is not None:
                        cache_hit_count += 1
        else:
            log_cache = {}

        clear_screen()
        write_box_top()
        write_box_line("A V V I O   E L A B O R A Z I O N E   L O T T O", align="Center", color=CYAN)
        write_box_sep()
        if is_photo:
            write_box_line(f"  File da elaborare : {len(files)} ({total_mb} MB)")
            mode_str = 'solo verifica foto' if mode == 'verify' else ('compressione foto' + (' + verifica + retry' if cfg['PhotoVerify'] else ' (senza verifica)'))
            write_box_line(f"  Modalita'         : {mode_str}")
            write_box_line(f"  JPEG              : qualita' {cfg['PhotoQuality']}, {'progressivo' if cfg['PhotoProgressive'] else 'baseline'}", color=GRAY)
            if cfg['PhotoVerify']:
                write_box_line(f"  Soglia SSIM       : {cfg['PhotoSsim']:.3f}", color=GRAY)
        elif is_audio:
            write_audio_summary(audio_infos, src_root)
            write_box_sep()
            active_cnt = sum(1 for p in audio_plan if not p.get('Skip'))
            skip_cnt = len(audio_plan) - active_cnt
            vbr_str = 'VBR' if audio_spec['Key'] == 'opus' else 'CBR/ABR'
            lay_str = f"Aggrega per Artista/Album (fallback: '{fb_artist}'/'{fb_album}')" if cfg['AudioLayout'] == 'artist_album' else 'Specchia struttura cartelle (mirror)'
            write_box_line(f"  Da convertire     : {active_cnt} file" + (f" (saltati: {skip_cnt})" if skip_cnt > 0 else ""))
            write_box_line(f"  Formato target    : {audio_spec['Label']} ({audio_spec['Ext']}) @ {cfg['OpusBitrate']} kb/s {vbr_str}", color=GREEN)
            write_box_line(f"  Organizzazione    : {lay_str}", color=GRAY)
            meta_desc = 'OpusTags nativo (ARTIST multipli separati) + tag' if audio_spec['Key'] == 'opus' else 'tag copiati via ffmpeg (ID3v2 / MP4)'
            write_box_line(f"  Metadati          : {meta_desc}", color=GRAY)
            write_box_line(f"  Copertina         : {'cover.jpeg per cartella album (incorporata o da cartella)' if cfg['OpusCover'] else 'disattivata'}", color=GRAY)
        else:
            active_lut = get_active_lut_path()
            write_box_line(f"  File da elaborare : {len(files)} ({total_mb} MB)")
            modes_map = {
                'compress': 'solo compressione',
                'full': 'compressione + verifica VMAF + retry',
                'master': "Master colorato (LUT + alta qualita')",
                'verify': 'solo verifica'
            }
            write_box_line(f"  Modalita'         : {modes_map.get(mode, mode)}")
            if enc:
                if mode == 'master':
                    if enc == 'nvenc':
                        enc_desc = f"NVIDIA NVENC (CQ {cfg['MasterNvencCq']}, preset {cfg['NvencPreset']})"
                    elif enc == 'qsv':
                        enc_desc = f"Intel QSV (global_quality {cfg['MasterQsvQuality']}, veryslow)"
                    else:
                        enc_desc = f"x265 (CRF {cfg['MasterX265Crf']}, preset {cfg['X265Preset']})"
                elif enc == 'nvenc':
                    enc_desc = f"NVIDIA NVENC (CQ {cfg['NvencCq']}, preset {cfg['NvencPreset']})"
                elif enc == 'qsv':
                    enc_desc = f"Intel QSV (global_quality {cfg['QsvQuality']})"
                else:
                    enc_desc = f"x265 (CRF {cfg['X265Crf']}, preset {cfg['X265Preset']})"
                ten_note = ' (output 10-bit)' if bool(cfg.get('Force10Bit', True)) else ''
                write_box_line(f"  Encoder           : {enc_desc}{ten_note}", color=GRAY)
            if active_lut:
                write_box_line(f"  LUT 3D            : {os.path.basename(active_lut)} ({cfg['LutInterp']})", color=YELLOW)
                if mode in ('compress', 'full'):
                    write_box_line("  ATTENZIONE        : LUT attiva -> applicata a TUTTI i video del lotto!", color=YELLOW)
            if mode != 'verify':
                if cfg['AudioMode'] == 'copy': a_txt = 'copia originale'
                elif cfg['AudioMode'] == 'aac': a_txt = f"AAC {cfg['AacBitrate']}k"
                else: a_txt = f"auto (PCM -> AAC {cfg['AacBitrate']}k, altri in copia)"
                write_box_line(f"  Audio             : {a_txt}", color=GRAY)
            if mode == 'master':
                if not has_vmaf:
                    write_box_line("  Verifica VMAF     : NO (libvmaf non disponibile)", color=GRAY)
                elif bool(cfg.get('MasterVerify', True)):
                    write_box_line(f"  Verifica VMAF     : SI (soglia {cfg['VmafThreshold']}, 1 frame ogni {cfg['VmafSubsample']})", color=GRAY)
                else:
                    write_box_line("  Verifica VMAF     : NO (disattivata per Master [12])", color=YELLOW)
            elif mode in ('full', 'verify'):
                v_tags = []
                if bool(cfg.get('VmafAuto4k', True)):
                    v_tags.append('auto 4K')
                if bool(cfg.get('VmafFastSample', True)):
                    v_tags.append('3x10s')
                v4k_note = f" ({', '.join(v_tags)})" if v_tags else ''
                write_box_line(f"  Soglia VMAF       : {cfg['VmafThreshold']}{v4k_note}", color=GRAY)

        del_col = YELLOW if cfg['DeleteOriginals'] else GRAY
        del_txt = 'SI (elimina sorgente dopo conversione OK)' if cfg['DeleteOriginals'] else 'NO (mantieni sorgenti)'
        write_box_line(f"  Elimina originali : {del_txt}", color=del_col)
        if not is_audio and cache_hit_count > 0:
            if use_log_cache:
                write_box_line(f"  Log precedenti    : {cache_hit_count} file gia' verificati/elaborati (verranno saltati)", color=CYAN)
            else:
                write_box_line(f"  Log precedenti    : {cache_hit_count} file trovati ma IGNORATI (riesecuzione completa)", color=YELLOW)
        write_box_line(f"  Output            : {out_root}")
        has_master_vmaf_toggle = (not is_photo and not is_audio and mode == 'master' and has_vmaf)
        has_lut_disable_toggle = (not is_photo and not is_audio and mode in ('compress', 'full') and bool(active_lut))
        has_log_cache_toggle = (not is_audio and cache_hit_count > 0)
        if has_master_vmaf_toggle or has_lut_disable_toggle or has_log_cache_toggle:
            write_box_sep()
            if has_master_vmaf_toggle:
                write_box_line("  Premi [v] per attivare/disattivare la verifica VMAF su Master [12]", color=YELLOW)
            if has_lut_disable_toggle:
                write_box_line("  Premi [l] per disattivare la LUT su questo lotto", color=YELLOW)
            if has_log_cache_toggle:
                write_box_line("  Premi [r] per attivare/disattivare il riutilizzo dei log precedenti", color=YELLOW)
        write_box_bottom()

        if is_audio:
            write_audio_dry_run_preview(audio_plan, src_root, out_root)
            ans = read_box_prompt("Procedo? (s=avvia / m=modifica opzioni audio / n=annulla) [s]")
            if ans.lower() == 'm':
                invoke_audio_quick_options(audio_infos)
                fallbacks_asked = True
                if not test_audio_encoder_available(cfg['AudioFormat']):
                    print_color("Encoder non disponibile per il formato scelto, ripristino Opus.", YELLOW)
                    cfg['AudioFormat'] = 'opus'
                    save_config()
                files = get_media_files('audio')
                audio_infos = [get_audio_info(str(f)) for f in files]
                total_mb = round(sum(f.stat().st_size for f in files) / (1024*1024), 1) if files else 0
                continue
            if ans and not ans.lower().startswith(('s', 'y')):
                return
            if cfg['AudioLayout'] == 'artist_album' and not fallbacks_asked and sys.stdin.isatty():
                fb_artist, fb_album = read_audio_fallbacks(audio_infos)
                save_config()
                audio_plan = plan_audio_outputs(audio_infos, src_root, out_root, cfg['AudioLayout'], fb_artist, fb_album, audio_spec['Ext'], cfg['Overwrite'])
            break
        elif has_master_vmaf_toggle or has_lut_disable_toggle or has_log_cache_toggle:
            opts = ['s = avvia']
            if has_master_vmaf_toggle:
                opts.append('v = attiva/disattiva VMAF')
            if has_lut_disable_toggle:
                opts.append('l = disattiva LUT')
            if has_log_cache_toggle:
                opts.append('r = ignora/usa log')
            opts.append('n = annulla')
            ans = read_box_prompt(f"Procedo? ({', '.join(opts)}) [s]")
            if has_master_vmaf_toggle and ans.lower() == 'v':
                cfg['MasterVerify'] = not bool(cfg.get('MasterVerify', True))
                save_config()
                continue
            if has_lut_disable_toggle and ans.lower() == 'l':
                cfg['LutEnabled'] = False
                save_config()
                continue
            if has_log_cache_toggle and ans.lower() == 'r':
                use_log_cache = not use_log_cache
                continue
            if ans and not ans.lower().startswith(('s', 'y')):
                return
            break
        else:
            ans = read_box_prompt("Procedo? (s/n) [s]")
            if ans and not ans.lower().startswith(('s', 'y')):
                return
            break

    os.makedirs(out_root, exist_ok=True)
    if is_photo:
        cols = ['File', 'InMB', 'OutMB', 'Saved', 'Quality', 'SSIM', 'Meta', 'Status']
    elif is_audio:
        cols = ['File', 'InMB', 'OutMB', 'Saved', 'Formato', 'Bitrate', 'Tags', 'Cover', 'Status']
    else:
        cols = ['File', 'InMB', 'OutMB', 'Saved', 'Quality', 'VMAF', 'Audio', 'Status']

    active_log_cache = log_cache if (use_log_cache and not cfg['Overwrite']) else None
    log_file = os.path.join(out_root, f"log_{kind}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
    logged_rows = 0
    interrupted = False
    results = []
    deleted_count = 0
    not_deleted = 0
    start_t = time.time()

    total_items = len(audio_plan) if is_audio else len(files)
    try:
        for idx in range(total_items):
            if is_audio:
                item = audio_plan[idx]
                a_info = item['Info']
                a_dst = item['Dst']
                f = a_info['Path']
                write_centered_progress(current=idx + 1, total=total_items, file_name=f.name)
                r = invoke_audio_job(f, src_root, out_root, dst_path=a_dst, info=a_info, skip=item.get('Skip', False), skip_reason=item.get('Reason', ''))
            else:
                f = files[idx]
                write_centered_progress(current=idx + 1, total=total_items, file_name=f.name)
                if is_photo:
                    r = invoke_photo_job(f, mode, src_root, out_root, log_cache=active_log_cache)
                else:
                    r = invoke_video_job(f, mode, enc, src_root, out_root, log_cache=active_log_cache)

            if mode != 'verify' and cfg['DeleteOriginals']:
                if r['Status'] in ('OK', 'COMPRESSO (non verificato)', 'MASTER COLORATO (non verificato)'):
                    src_to_del = r[' _SrcPath'] if ' _SrcPath' in r else r.get('_SrcPath', str(f))
                    dst_created = r.get('_DstPath') or os.path.join(out_root, str(f)[len(src_root):].lstrip('/\\'))
                    if remove_source_file(src_to_del, dst_created):
                        deleted_count += 1
                        r['Status'] = f"{r['Status']} (orig. eliminato)"
                    else:
                        not_deleted += 1
                else:
                    not_deleted += 1

            r.pop('_SrcPath', None)
            r.pop('_DstPath', None)
            results.append(r)
            if append_batch_log_row(log_file, cols, r):
                logged_rows += 1

            st = r['Status']
            if st == 'OK (da log)': color = CYAN
            elif st.startswith('SALTATO') and '(da log)' in st: color = GRAY
            elif 'OK' in st or 'COMPRESS' in st or 'MASTER' in st: color = GREEN
            elif 'ESISTENTE' in st or 'GIA' in st: color = GRAY
            else: color = YELLOW

            if is_photo: m_txt = f"SSIM={r['SSIM']}  meta={r['Meta']}"
            elif is_audio: m_txt = f"fmt={r['Formato']}  tags={r['Tags']}  cover={r['Cover']}"
            else: m_txt = f"VMAF={r['VMAF']}"
            print_color(f"   -> {r['Status']}  {r['InMB']} -> {r['OutMB']} MB  (-{r['Saved']}%)  {m_txt}", color)
    except KeyboardInterrupt:
        interrupted = True
        print_color(f"\nElaborazione interrotta dall'utente ({logged_rows}/{total_items} file completati).", YELLOW)

    elapsed = time.time() - start_t

    print()
    write_box_top()
    title_txt = "R I E P I L O G O   P A R Z I A L E" if interrupted else "R I E P I L O G O   E L A B O R A Z I O N E"
    write_box_line(title_txt, align="Center", color=YELLOW if interrupted else CYAN)
    write_box_bottom()
    print()
    if results:
        print(format_table(results, cols))

    done = [r for r in results if r['OutMB'] is not None]
    if done:
        in_tot = sum(r['InMB'] for r in done)
        out_tot = sum(r['OutMB'] for r in done)
        saved_pct = ((1 - out_tot / in_tot) * 100) if in_tot else 0
        h = int(elapsed // 3600)
        m = int((elapsed % 3600) // 60)
        s = int(elapsed % 60)
        time_str = f"{h:02d}:{m:02d}:{s:02d}"
        del_msg = f"  |  Originali eliminati: {deleted_count}" if deleted_count > 0 else ""
        if cfg['DeleteOriginals'] and not_deleted > 0:
            del_msg += f" ({not_deleted} mantenuti)"
        print_color(f"\nTotale: {in_tot:.1f} MB -> {out_tot:.1f} MB  (risparmio {saved_pct:.0f}%)  in {time_str}{del_msg}", GREEN)
    bad = [r for r in results if re.search(r'SOTTO|ERRORE|non letto|MANCA|METADATI', r['Status'])]
    if bad:
        print_color(f"\nDA CONTROLLARE ({len(bad)}):", YELLOW)
        for b in bad:
            print_color(f"  - {b['File']}  [{b['Status']}]", YELLOW)
        if is_photo:
            print_color("Per i 'SOTTO SOGLIA': alza la qualita' foto in [6] (es. 93) o tieni l'originale.", YELLOW)
        elif is_audio:
            print_color("Per gli errori: controlla il file sorgente con [2] o l'installazione di ffmpeg.", YELLOW)
        else:
            print_color("Per i 'SOTTO SOGLIA': abbassa la qualita' numerica (es. 21) in [6] o tieni l'originale.", YELLOW)

    if results and not os.path.exists(log_file):
        try:
            with open(log_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
                writer.writeheader()
                writer.writerows(results)
        except Exception:
            pass
    if os.path.exists(log_file):
        lbl = "Log parziale salvato" if interrupted else "Log salvato"
        print_color(f"{lbl}: {log_file}", YELLOW if interrupted else GRAY)
    wait_enter()

def show_scan():
    if not test_source(): return
    vids = get_media_files('video') if has_ffmpeg else []
    pics = get_media_files('photo') if magick_exe else []
    auds = get_media_files('audio') if has_ffmpeg else []
    
    if not vids and not pics and not auds:
        print_color("Nessun file video, JPEG o audio trovato nella cartella.", YELLOW)
        wait_enter()
        return

    if vids:
        print_color("\nVIDEO", CYAN)
        rows = []
        for f in vids:
            i = get_video_info(str(f))
            if not i: continue
            mb = round(f.stat().st_size / (1024*1024), 1)
            mbps = round((f.stat().st_size * 8 / i['Duration'] / 1e6), 1) if i['Duration'] > 0 else None
            rows.append({
                'File': f.name, 'MB': mb,
                'Codec': i['Codec'], 'Res': f"{i['Width']}x{i['Height']}", 'FPS': round(i['Fps'], 2),
                'PixFmt': i['PixFmt'], 'Trc': i['Trc'], 'Audio': i['ACodec'], 'Sec': round(i['Duration'], 1),
                'Mbps': mbps
            })
        print(format_table(rows, ['File', 'MB', 'Codec', 'Res', 'FPS', 'PixFmt', 'Trc', 'Audio', 'Sec', 'Mbps']))
        tot_mb = sum(f.stat().st_size for f in vids) / (1024*1024)
        print(f"Totale video: {len(vids)} file, {tot_mb:.1f} MB")
        print_color("Nota: 'Trc' diverso da bt709 (es. arib-std-b67 = HLG) indica HDR/Log; DJI D-Log M usa tag bt709 (10-bit).", GRAY)

    if pics:
        print_color("\nFOTO (JPEG)", CYAN)
        rows = []
        for f in pics:
            i = get_photo_info(str(f))
            mb = round(f.stat().st_size / (1024*1024), 1)
            rows.append({
                'File': f.name, 'MB': mb,
                'Res': f"{i['Width']}x{i['Height']}" if i else '?',
                'Q stimata': i['Q'] if i else '?',
                'Croma': i['Sampling'] if i else '?'
            })
        print(format_table(rows, ['File', 'MB', 'Res', 'Q stimata', 'Croma']))
        tot_mb = sum(f.stat().st_size for f in pics) / (1024*1024)
        print(f"Totale foto: {len(pics)} file, {tot_mb:.1f} MB")
        print_color("Nota: le foto con 'Q stimata' <= qualita' foto impostata vengono saltate (gia' compresse).", GRAY)

    if auds:
        print_color("\nAUDIO (Libreria musicale / Audio)", CYAN)
        rows = []
        infos = []
        for f in auds:
            ai = get_audio_info(str(f))
            infos.append(ai)
            mb = round(f.stat().st_size / (1024*1024), 1)
            codec_lbl = (ai['Codec'] or f.suffix.lstrip('.')).upper()
            if ai['BitsPerSample']:
                codec_lbl = f"{codec_lbl} {ai['BitsPerSample']}b"
            rows.append({
                'File': f.name,
                'MB': mb,
                'Codec': codec_lbl,
                'kHz': format_sample_rate(ai['SampleRate']),
                'Durata': format_duration(ai['Duration']),
                'Artista': ai['AlbumArtist'] or ai['Artist'] or ('Various Artists' if ai['Compilation'] else '-'),
                'Album': ai['Album'] or '-',
                'Cover': 'incorporata' if ai['HasEmbeddedCover'] else ('cartella' if find_folder_cover(f.parent) else '-')
            })
        print(format_table(rows, ['File', 'MB', 'Codec', 'kHz', 'Durata', 'Artista', 'Album', 'Cover']))
        tot_mb = sum(f.stat().st_size for f in auds) / (1024*1024)
        tot_dur = sum(x['Duration'] for x in infos)
        print(f"Totale audio: {len(auds)} file, {tot_mb:.1f} MB, durata {format_duration(tot_dur)}")
        
    wait_enter()

def show_video_test():
    if not has_ffmpeg:
        print_color('ffmpeg/ffprobe non trovati nel PATH: test video non disponibile.', RED)
        wait_enter(); return
    enc = resolve_encoder()
    if not enc:
        print_color('Nessun encoder video disponibile (vedi [6] Impostazioni).', RED)
        wait_enter(); return
    if not has_vmaf:
        print_color('libvmaf non disponibile in ffmpeg: calcolo del punteggio non disponibile.', YELLOW)

    default = ''
    if cfg['SourceDir'] and os.path.isdir(cfg['SourceDir']):
        vids = get_media_files('video')
        if vids:
            default = str(vids[0])

    lut_path = get_active_lut_path() or ''
    clear_screen()
    write_box_top()
    write_box_line("TEST QUALITA VIDEO (CONFRONTO CQ / CRF)", align="Center", color=CYAN)
    write_box_sep()
    write_box_line("  Trascina un file video o premi Invio per usare il default.", color=GRAY)
    if default:
        write_box_line(f"  Default: {os.path.basename(default)}", color=CYAN)
    if lut_path:
        write_box_line(f"  LUT attiva: {os.path.basename(lut_path)} ({cfg['LutInterp']})", color=YELLOW)
    write_box_bottom()

    r = read_box_prompt("Video di prova")
    if not r: r = default
    r = r.strip().strip('"\'')
    if r.lower() in ['q', 'annulla', 'exit', '0']:
        return
    if not r or not os.path.isfile(r):
        print_color("File video non valido o non trovato.", YELLOW)
        wait_enter(); return
    
    info = get_video_info(r)
    if not info:
        print_color("Impossibile leggere le informazioni del video.", RED)
        wait_enter(); return

    f_size = os.path.getsize(r)
    f_name = os.path.basename(r)
    print_color(f"\n{f_name}: {f_size/(1024*1024):.1f} MB, {info['Width']}x{info['Height']} @ {info['Fps']:.2f} fps, dur {info['Duration']:.1f}s, croma {info['PixFmt']}", CYAN)

    dur_sec = read_int_range('Durata spezzone di test in secondi (0 = intero file)', 10, 0, 300)

    def_q = '20,23,26,29' if enc in ['nvenc', 'qsv'] else '18,20,22,24'
    if enc == 'nvenc': q_prompt = 'Valori CQ hevc_nvenc da provare'
    elif enc == 'qsv': q_prompt = 'Valori global_quality QSV da provare'
    else: q_prompt = 'Valori CRF x265 da provare'

    q_input = read_default(q_prompt, def_q)
    q_list = []
    for s in q_input.split(','):
        try:
            n = int(s.strip())
            if 10 <= n <= 45:
                q_list.append(n)
        except ValueError:
            pass

    if not q_list:
        print_color("Nessun valore di qualita valido specificato.", YELLOW)
        wait_enter(); return

    tmp = os.path.join(tempfile.gettempdir(), 'squeeze-video-test')
    os.makedirs(tmp, exist_ok=True)
    try:
        rows = []
        for idx, q in enumerate(q_list, 1):
            write_centered_progress(current=idx, total=len(q_list), file_name=f"Test q={q} ({enc})")
            out_ext = Path(r).suffix
            dst = os.path.join(tmp, f"test_q{q}{out_ext}")

            if not invoke_encode(src=r, dst=dst, info=info, enc=enc, q=q, duration=dur_sec, lut_path=lut_path):
                print_color(f"   errore nella codifica a q={q}", RED)
                continue

            out_len = os.path.getsize(dst)
            clip_mb = round(out_len / (1024*1024), 2)

            if dur_sec > 0 and info['Duration'] > dur_sec:
                est_bytes = (out_len / dur_sec) * info['Duration']
                est_total_mb = round(est_bytes / (1024*1024), 1)
                est_saved = round((1 - (est_bytes / f_size)) * 100, 0)
            else:
                est_total_mb = round(out_len / (1024*1024), 1)
                est_saved = round((1 - (out_len / f_size)) * 100, 0)

            vmaf = None
            if has_vmaf:
                print_color('   calcolo VMAF ...', GRAY)
                vmaf = measure_vmaf(dist=dst, ref=r, sub=cfg['VmafSubsample'], duration=dur_sec, lut_path=lut_path, info=info)

            rows.append({
                'CQ/CRF': q,
                'Clip MB': clip_mb,
                'Est Totale': f"{est_total_mb} MB",
                'Risparmio': f"{est_saved:.0f}%",
                'VMAF': round(vmaf, 2) if vmaf is not None else 'n/d'
            })

        print()
        write_box_top()
        write_box_line("R I S U L T A T I   T E S T   V I D E O", align="Center", color=CYAN)
        write_box_bottom()
        print()
        print(format_table(rows, ['CQ/CRF', 'Clip MB', 'Est Totale', 'Risparmio', 'VMAF']))
        print_color("\nScegli il valore con VMAF sopra la tua soglia (es. 96) e impostalo in [6] Impostazioni.", GRAY)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    wait_enter()

def show_photo_test():
    if not magick_exe:
        print_color("ImageMagick non trovato.", RED)
        wait_enter(); return
        
    default = ''
    if cfg['SourceDir'] and os.path.isdir(cfg['SourceDir']):
        pics = get_media_files('photo')
        if pics:
            default = str(pics[0])

    clear_screen()
    write_box_top()
    write_box_line("TEST QUALITA FOTO (CONFRONTO Q)", align="Center", color=CYAN)
    write_box_sep()
    write_box_line("  Trascina una foto o premi Invio per usare il default.", color=GRAY)
    if default:
        write_box_line(f"  Default: {os.path.basename(default)}", color=CYAN)
    write_box_bottom()
            
    r = read_box_prompt("Foto di prova")
    if not r: r = default
    r = r.strip().strip('"\'')
    if r.lower() in ['q', 'annulla', 'exit', '0']:
        return
    if not r or not os.path.isfile(r):
        print_color("File non valido o non trovato.", YELLOW)
        wait_enter(); return
        
    info = get_photo_info(r)
    if not info:
        print_color("Immagine non leggibile.", RED)
        wait_enter(); return
        
    f_size = os.path.getsize(r)
    f_name = os.path.basename(r)
    print(f"\n{f_name}: {f_size/(1024*1024):.2f} MB, {info['Width']}x{info['Height']}, qualita' stimata ~{info['Q']}, croma {info['Sampling']}")

    t = read_default('Qualita da provare (separate da virgola)', '80,85,88,90,92,95')
    q_list = []
    for s in t.split(','):
        try:
            n = int(s.strip())
            if 40 <= n <= 100:
                q_list.append(n)
        except ValueError:
            pass
            
    if not q_list:
        print_color("Nessun valore di qualita valido specificato.", YELLOW)
        wait_enter()
        return
    tmp = os.path.join(tempfile.gettempdir(), 'squeeze-test')
    os.makedirs(tmp, exist_ok=True)
    
    try:
        rows = []
        for q in q_list:
            o = os.path.join(tmp, f"q{q}.jpg")
            print_color(f"  provo Q={q} ...", GRAY)
            if not invoke_photo_encode(r, o, info, q):
                continue
                
            out_len = os.path.getsize(o)
            ssim = measure_ssim(o, r)
            meta = test_photo_metadata(r, o)
            
            rows.append({
                'Quality': q,
                'MB': round(out_len / (1024*1024), 2),
                'Risparmio': f"{round((1 - out_len / f_size) * 100, 0):.0f}%",
                'SSIM': round(ssim, 4) if ssim is not None else None,
                'Metadati': meta['Text']
            })
            
        print()
        write_box_top()
        write_box_line("R I S U L T A T I   T E S T   F O T O", align="Center", color=CYAN)
        write_box_bottom()
        print()
        print(format_table(rows, ['Quality', 'MB', 'Risparmio', 'SSIM', 'Metadati']))
        print_color("\nScegli la qualita' piu' bassa con SSIM sopra la tua soglia (e Metadati OK), poi impostala in [6] -> G/H.", GRAY)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    wait_enter()

# ----------------------------------------------------------------------------
#  TUI INTERATTIVA
# ----------------------------------------------------------------------------
def select_folder():
    clear_screen()
    write_box_top()
    write_box_line("SELEZIONE CARTELLA SORGENTE", align="Center", color=CYAN)
    write_box_sep()
    write_box_line("  Trascina o incolla qui il percorso di una cartella.", color=GRAY)
    write_box_line("  OPPURE premi direttamente INVIO per aprire la finestra di selezione.", color=YELLOW)
    write_box_line("  (Scrivi 'q' o 'annulla' per uscire senza modificare)", color=GRAY)
    write_box_bottom()

    r = read_box_prompt("Cartella")
    if r.lower() in ['q', 'annulla', 'exit', '0']:
        return

    if not r:
        selected = None
        if shutil.which('zenity'):
            try:
                cmd = ['zenity', '--file-selection', '--directory', '--title=Scegli la cartella sorgente per Squeeze']
                if cfg['SourceDir'] and os.path.isdir(cfg['SourceDir']):
                    cmd.append(f"--filename={cfg['SourceDir']}/")
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode == 0 and res.stdout.strip():
                    selected = res.stdout.strip()
                else:
                    return
            except Exception:
                pass
        elif shutil.which('kdialog'):
            try:
                cmd = ['kdialog', '--getexistingdirectory', cfg['SourceDir'] or os.path.expanduser('~')]
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode == 0 and res.stdout.strip():
                    selected = res.stdout.strip()
                else:
                    return
            except Exception:
                pass

        if not selected:
            try:
                import tkinter as tk
                from tkinter import filedialog
                root = tk.Tk()
                root.withdraw()
                root.attributes('-topmost', True)
                init_dir = cfg['SourceDir'] if cfg['SourceDir'] and os.path.isdir(cfg['SourceDir']) else None
                selected = filedialog.askdirectory(title="Scegli la cartella per Squeeze", initialdir=init_dir)
                root.destroy()
            except Exception:
                pass

        if selected:
            r = selected
        else:
            return

    r = r.strip().strip('"\'').rstrip('/\\')
    if os.path.isdir(r):
        cfg['SourceDir'] = os.path.abspath(r).rstrip('/\\')
        save_config()
        print_color(f"\nCartella impostata: {cfg['SourceDir']}", GREEN)
        time.sleep(0.8)
    else:
        print_color("\nPercorso non valido o cartella non trovata.", YELLOW)
        wait_enter()

def select_lut():
    luts_folder = script_dir / 'luts'
    while True:
        found = []
        seen = set()
        search_roots = [luts_folder]
        if cfg['SourceDir'] and os.path.isdir(cfg['SourceDir']):
            search_roots.append(Path(cfg['SourceDir']))
        for sr in search_roots:
            if sr.is_dir():
                for item in sorted(sr.iterdir(), key=lambda p: p.name.lower()):
                    if item.is_file() and item.suffix.lower() in ('.cube', '.3dl'):
                        k = str(item.resolve()).lower() if os.name == 'nt' else str(item.resolve())
                        if k not in seen:
                            seen.add(k)
                            found.append((item, 'luts/' if item.parent == luts_folder else 'sorgente'))

        clear_screen()
        write_box_top()
        write_box_line("GESTIONE LUT 3D (.cube / .3dl)", align="Center", color=CYAN)
        write_box_sep()

        cur_path = str(cfg.get('LutPath') or '').strip()
        cur_ok = bool(cur_path and os.path.isfile(cur_path))
        if cfg['LutEnabled'] and cur_ok:
            write_box_line(f"  Stato attuale : ATTIVA - {os.path.basename(cur_path)}", color=YELLOW)
            write_box_line(f"  Percorso      : {cur_path}", color=GRAY)
        elif cfg['LutEnabled'] and cur_path:
            write_box_line(f"  Stato attuale : ATTIVA ma file mancante ({cur_path})", color=RED)
        elif cur_path:
            write_box_line(f"  Stato attuale : DISATTIVATA (salvata: {os.path.basename(cur_path)})", color=GRAY)
        else:
            write_box_line("  Stato attuale : DISATTIVATA (nessuna LUT selezionata)", color=GRAY)
        write_box_line(f"  Interpolazione: {cfg['LutInterp']}", color=GRAY)
        write_box_sep()

        if found:
            write_box_line("  LUT trovate (luts/ accanto allo script o cartella sorgente):", color=CYAN)
            for idx, (item, tag) in enumerate(found, 1):
                write_box_line(f"   [{idx}] {item.name}  ({tag})")
        else:
            write_box_line("  Nessun file .cube trovato in:", color=YELLOW)
            write_box_line(f"    {luts_folder}", color=GRAY)
            write_box_line("  Scarica la LUT ufficiale DJI (es. Osmo Action 4 D-Log M -> Rec.709)", color=GRAY)
            write_box_line("  da https://www.dji.com/it/lut e copiala in luts/ oppure usa [B].", color=GRAY)

        write_box_sep()
        if cur_path:
            tog_lbl = 'Disattiva LUT (mantieni file)' if cfg['LutEnabled'] else 'Riattiva LUT corrente'
            write_box_line(f"   [T] {tog_lbl}", color=YELLOW)
        write_box_line("   [B] Sfoglia o incolla percorso file .cube / .3dl")
        write_box_line("   [D] Disattiva e azzera LUT", color=GRAY)
        write_box_line("   [0] Torna indietro", color=CYAN)
        write_box_bottom()

        ans = read_box_prompt("Scelta").strip()
        upper = ans.upper()
        if upper in ('0', 'Q'):
            save_config()
            return
        elif upper == 'T' and cur_path:
            cfg['LutEnabled'] = not bool(cfg['LutEnabled'])
            save_config()
        elif upper == 'D':
            cfg['LutEnabled'] = False
            cfg['LutPath'] = ''
            save_config()
        elif upper == 'B':
            print_color("  Incolla il percorso del file .cube oppure premi INVIO per sfogliare:", GRAY)
            p = read_box_prompt("File LUT")
            if not p:
                selected = None
                init_dir = str(luts_folder) if luts_folder.is_dir() else (cfg['SourceDir'] if cfg['SourceDir'] and os.path.isdir(cfg['SourceDir']) else os.path.expanduser('~'))
                if shutil.which('zenity'):
                    try:
                        cmd = ['zenity', '--file-selection', '--title=Seleziona file LUT 3D (.cube / .3dl)',
                               '--file-filter=LUT 3D (*.cube *.3dl) | *.cube *.3dl', f"--filename={init_dir}/"]
                        res = subprocess.run(cmd, capture_output=True, text=True)
                        if res.returncode == 0 and res.stdout.strip():
                            selected = res.stdout.strip()
                    except Exception:
                        pass
                elif shutil.which('kdialog'):
                    try:
                        cmd = ['kdialog', '--getopenfilename', init_dir, '*.cube *.3dl|LUT 3D']
                        res = subprocess.run(cmd, capture_output=True, text=True)
                        if res.returncode == 0 and res.stdout.strip():
                            selected = res.stdout.strip()
                    except Exception:
                        pass
                if not selected:
                    try:
                        import tkinter as tk
                        from tkinter import filedialog
                        root = tk.Tk()
                        root.withdraw()
                        root.attributes('-topmost', True)
                        selected = filedialog.askopenfilename(title="Seleziona file LUT 3D", initialdir=init_dir,
                                                              filetypes=[("LUT 3D", "*.cube *.3dl"), ("Tutti i file", "*.*")])
                        root.destroy()
                    except Exception:
                        pass
                if selected:
                    p = selected
            p = str(p or '').strip().strip('"\'')
            if p and os.path.isfile(p):
                cfg['LutPath'] = os.path.abspath(p)
                cfg['LutEnabled'] = True
                save_config()
                print_color(f"  LUT attivata: {os.path.basename(cfg['LutPath'])}", GREEN)
                time.sleep(0.7)
            elif p:
                print_color("  File LUT non trovato.", YELLOW)
                time.sleep(1.0)
        else:
            try:
                num = int(ans)
                if 1 <= num <= len(found):
                    cfg['LutPath'] = str(found[num - 1][0].resolve())
                    cfg['LutEnabled'] = True
                    save_config()
                    print_color(f"  LUT attivata: {found[num - 1][0].name}", GREEN)
                    time.sleep(0.7)
            except ValueError:
                pass

# ----------------------------------------------------------------------------
#  RINOMINA MASSIVA ([14])
# ----------------------------------------------------------------------------
ITALIAN_MONTHS = ['', 'gen', 'feb', 'mar', 'apr', 'mag', 'giu', 'lug', 'ago', 'set', 'ott', 'nov', 'dic']
RENAME_UNDO_FILENAME = '.squeeze_rename_undo.json'

def get_rename_exclude_dirs():
    src = Path(cfg['SourceDir'])
    return [
        get_out_dir(),
        get_master_out_dir(),
        str(src / 'colored'),
        get_opus_dir(),
        str(src / 'opus'),
        str(src / 'm4a'),
        str(src / 'aac'),
        str(src / 'mp3'),
        str(src / 'out'),
    ]

def get_rename_target_files(scope='video'):
    src = Path(cfg['SourceDir'])
    if not src.is_dir():
        return []
    excl = get_rename_exclude_dirs()
    video_exts = {e.lower() for e in cfg['Extensions']}
    photo_exts = {e.lower() for e in cfg['PhotoExtensions']}
    audio_exts = {e.lower() for e in cfg['OpusExtensions']}
    side_exts = {e.lower() for e in cfg['SidecarExts']}

    iterator = src.rglob('*') if cfg.get('Recurse') else src.iterdir()
    all_files = []
    for f in iterator:
        if not f.is_file():
            continue
        if any(is_under(f, d) for d in excl):
            continue
        if f.name.lower() == RENAME_UNDO_FILENAME:
            continue
        if f.name.startswith('squeeze_log_') and f.suffix.lower() == '.csv':
            continue
        if f.suffix.lower() == '.part':
            continue
        all_files.append(f)
    all_files.sort()

    if scope == 'all':
        media_exts = video_exts | photo_exts | audio_exts
        media_by_dir = {}
        for f in all_files:
            if f.suffix.lower() in media_exts:
                d_key = str(f.parent).lower() if os.name == 'nt' else str(f.parent)
                media_by_dir.setdefault(d_key, []).append(f.stem.lower())
        filtered = []
        for f in all_files:
            if f.suffix.lower() in side_exts:
                d_key = str(f.parent).lower() if os.name == 'nt' else str(f.parent)
                st = f.stem.lower()
                if any(st.startswith(mb) for mb in media_by_dir.get(d_key, [])):
                    continue
            filtered.append(f)
        return filtered

    if scope == 'photo':
        exts = photo_exts
    elif scope == 'media':
        exts = video_exts | photo_exts
    elif scope == 'audio':
        exts = audio_exts
    else:
        exts = video_exts

    return [f for f in all_files if f.suffix.lower() in exts]

def get_date_from_filename(base_name):
    patterns = [
        (re.compile(r'(?:^|[^0-9])(?:DJI|VID|IMG|PXL|MVIMG)[_-]?(\d{4})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})(?:[^0-9]|$)', re.IGNORECASE), True),
        (re.compile(r'(?:^|[^0-9])(\d{4})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})(?:[^0-9]|$)'), True),
        (re.compile(r'(?:^|[^0-9])(\d{4})-(\d{2})-(\d{2})[T _-](\d{2})[:-](\d{2})[:-](\d{2})(?:[^0-9]|$)'), True),
        (re.compile(r'(?:^|[^0-9])(\d{4})-(\d{2})-(\d{2})(?:[^0-9]|$)'), False),
    ]
    for rx, has_time in patterns:
        m = rx.search(base_name)
        if not m:
            continue
        try:
            yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if not (1990 <= yr <= 2099 and 1 <= mo <= 12 and 1 <= dy <= 31):
                continue
            if has_time:
                hr, mn, sc = int(m.group(4)), int(m.group(5)), int(m.group(6))
                if not (0 <= hr <= 23 and 0 <= mn <= 59 and 0 <= sc <= 59):
                    continue
                return datetime(yr, mo, dy, hr, mn, sc), True
            return datetime(yr, mo, dy, 12, 0, 0), False
        except ValueError:
            continue
    return None

def get_file_media_date(file_path):
    p = Path(file_path)
    from_name = get_date_from_filename(p.stem)
    if from_name is not None:
        return from_name[0], 'nome', from_name[1]

    ext = p.suffix.lower()
    video_exts = {e.lower() for e in cfg['Extensions']}
    photo_exts = {e.lower() for e in cfg['PhotoExtensions']}

    if ext in video_exts and has_ffmpeg:
        try:
            res = subprocess.run(
                ['ffprobe', '-v', 'quiet', '-print_format', 'json',
                 '-show_entries', 'format_tags=creation_time:stream_tags=creation_time',
                 '--', str(p)],
                capture_output=True, text=True, encoding='utf-8', errors='replace'
            )
            if res.returncode == 0 and res.stdout.strip():
                obj = json.loads(res.stdout)
                ct = (obj.get('format', {}).get('tags', {}) or {}).get('creation_time')
                if not ct:
                    for st in obj.get('streams', []) or []:
                        ct = (st.get('tags', {}) or {}).get('creation_time')
                        if ct:
                            break
                if ct:
                    ct_s = str(ct).strip()
                    if ct_s.endswith('Z'):
                        ct_s = ct_s[:-1] + '+00:00'
                    dt = datetime.fromisoformat(ct_s)
                    if dt.tzinfo is not None:
                        dt = dt.astimezone().replace(tzinfo=None)
                    return dt, 'meta', True
        except Exception:
            pass
    elif ext in photo_exts:
        if exiftool_exe:
            try:
                res = subprocess.run(
                    [exiftool_exe, '-s3', '-d', '%Y-%m-%d %H:%M:%S',
                     '-DateTimeOriginal', '-CreateDate', '--', str(p)],
                    capture_output=True, text=True, encoding='utf-8', errors='replace'
                )
                for ln in (res.stdout or '').splitlines():
                    s = ln.strip()
                    if s:
                        return datetime.strptime(s, '%Y-%m-%d %H:%M:%S'), 'meta', True
            except Exception:
                pass
        elif magick_exe:
            try:
                res = subprocess.run(
                    [magick_exe, 'identify', '-format', '%[EXIF:DateTimeOriginal]', '--', str(p)],
                    capture_output=True, text=True, encoding='utf-8', errors='replace'
                )
                raw = (res.stdout or '').strip()
                if raw:
                    return datetime.strptime(raw, '%Y:%m:%d %H:%M:%S'), 'meta', True
            except Exception:
                pass

    return datetime.fromtimestamp(p.stat().st_mtime), 'file', True

def sanitize_rename_part(text):
    if not text:
        return '', False
    clean = re.sub(r'[\\/:*?"<>|]', '-', text)
    return clean, (clean != text)

_RENAME_TOKEN_RX = re.compile(
    r'\{(?:YYYY-MM-DD|DD-MM-YYYY|YYYYMMDD|data0|data|YYYY|MM|DD|D|mese|HH-mm|HHmmss|nnn|nn|n)\}'
)

def expand_rename_template(template, dt, index):
    if not template:
        return ''
    mese = ITALIAN_MONTHS[dt.month]
    mapping = {
        '{YYYY-MM-DD}': dt.strftime('%Y-%m-%d'),
        '{DD-MM-YYYY}': dt.strftime('%d-%m-%Y'),
        '{YYYYMMDD}': dt.strftime('%Y%m%d'),
        '{data0}': f"{dt.day:02d} {mese} {dt.year}",
        '{data}': f"{dt.day} {mese} {dt.year}",
        '{YYYY}': f"{dt.year:04d}",
        '{MM}': f"{dt.month:02d}",
        '{DD}': f"{dt.day:02d}",
        '{D}': f"{dt.day}",
        '{mese}': mese,
        '{HH-mm}': dt.strftime('%H-%M'),
        '{HHmmss}': dt.strftime('%H%M%S'),
        '{nnn}': f"{index:03d}",
        '{nn}': f"{index:02d}",
        '{n}': f"{index}",
    }
    return _RENAME_TOKEN_RX.sub(lambda m: mapping.get(m.group(0), m.group(0)), template)

def _path_key(p):
    s = str(p)
    return s.lower() if os.name == 'nt' else s

def get_paired_sidecars(file_path, primary_keys):
    p = Path(file_path)
    side_exts = {e.lower() for e in cfg['SidecarExts']}
    base_low = p.stem.lower()
    res = []
    try:
        for s in sorted(p.parent.iterdir()):
            if not s.is_file():
                continue
            if _path_key(s) in primary_keys:
                continue
            if s.suffix.lower() not in side_exts:
                continue
            if s.stem.lower().startswith(base_low):
                suffix = s.stem[len(p.stem):]
                res.append((s, suffix))
    except Exception:
        pass
    return res

def build_rename_plan(files, head, tail, cutoff_hour=0):
    primary_keys = {_path_key(f) for f in files}
    planned_targets = set()
    rows = []
    day_counts = {}
    src_counts = {'nome': 0, 'meta': 0, 'file': 0}
    ok_count = 0
    already_count = 0
    unchanged_count = 0
    conflict_count = 0
    sidecar_count = 0
    any_sanitized = False

    for idx, f in enumerate(files, start=1):
        dt, d_src, has_time = get_file_media_date(f)
        eff_dt = dt
        if cutoff_hour > 0 and has_time and eff_dt.hour < cutoff_hour:
            eff_dt = eff_dt - timedelta(days=1)
        src_counts[d_src] = src_counts.get(d_src, 0) + 1

        day_key = eff_dt.strftime('%Y-%m-%d')
        day_label = f"{eff_dt.day} {ITALIAN_MONTHS[eff_dt.month]} {eff_dt.year}"
        if day_key not in day_counts:
            day_counts[day_key] = {'Label': day_label, 'Count': 0}
        day_counts[day_key]['Count'] += 1

        raw_h = expand_rename_template(head, eff_dt, idx)
        raw_t = expand_rename_template(tail, eff_dt, idx)
        exp_h, san_h = sanitize_rename_part(raw_h)
        exp_t, san_t = sanitize_rename_part(raw_t)
        if san_h or san_t:
            any_sanitized = True

        already_h = bool(exp_h) and f.stem.lower().startswith(exp_h.lower())
        already_t = bool(exp_t) and f.stem.lower().endswith(exp_t.lower())

        status = 'OK'
        new_name = f.name
        new_full = f
        paired = []

        if exp_h == '' and exp_t == '':
            status = 'INVARIATO'
            unchanged_count += 1
        elif (exp_h == '' or already_h) and (exp_t == '' or already_t):
            status = 'GIA RINOMINATO'
            already_count += 1
        else:
            new_base = exp_h + f.stem + exp_t
            new_name = new_base + f.suffix
            new_full = f.parent / new_name
            new_key = _path_key(new_full)
            old_key = _path_key(f)

            exists_other = (new_key != old_key) and new_full.exists()
            if exists_other or new_key in planned_targets:
                status = 'CONFLITTO'
                conflict_count += 1
            else:
                planned_targets.add(new_key)
                ok_count += 1
                for sc, sc_suffix in get_paired_sidecars(f, primary_keys):
                    sc_new_name = new_base + sc_suffix + sc.suffix
                    sc_new_full = sc.parent / sc_new_name
                    sc_new_key = _path_key(sc_new_full)
                    sc_old_key = _path_key(sc)
                    sc_exists = (sc_new_key != sc_old_key) and sc_new_full.exists()
                    if not sc_exists and sc_new_key not in planned_targets:
                        planned_targets.add(sc_new_key)
                        paired.append({
                            'OldFull': str(sc),
                            'OldName': sc.name,
                            'NewFull': str(sc_new_full),
                            'NewName': sc_new_name,
                        })
                        sidecar_count += 1

        rows.append({
            'File': f,
            'OldFull': str(f),
            'OldName': f.name,
            'NewFull': str(new_full),
            'NewName': new_name,
            'Status': status,
            'DateSource': d_src,
            'EffDate': eff_dt,
            'DayLabel': day_label,
            'Sidecars': paired,
        })

    ordered_days = {k: day_counts[k] for k in sorted(day_counts.keys())}
    return {
        'Rows': rows,
        'DayCounts': ordered_days,
        'DateSources': src_counts,
        'OkCount': ok_count,
        'AlreadyCount': already_count,
        'UnchangedCount': unchanged_count,
        'ConflictCount': conflict_count,
        'SidecarCount': sidecar_count,
        'AnySanitized': any_sanitized,
    }

def get_rename_undo_path():
    return Path(cfg['SourceDir']) / RENAME_UNDO_FILENAME

def read_rename_undo_batches():
    u_path = get_rename_undo_path()
    if not u_path.is_file():
        return []
    try:
        with open(u_path, 'r', encoding='utf-8-sig') as f:
            raw = json.load(f)
        if not isinstance(raw, list):
            return []
        return [b for b in raw if isinstance(b, dict) and b.get('Items')]
    except Exception:
        return []

def write_rename_undo_batches(batches):
    u_path = get_rename_undo_path()
    if not batches:
        try:
            if u_path.exists():
                u_path.unlink()
        except Exception:
            pass
        return
    try:
        with open(u_path, 'w', encoding='utf-8') as f:
            json.dump(batches, f, indent=2, ensure_ascii=False)
    except Exception:
        pass

def safe_rename_file(src_path, dst_path):
    src = Path(src_path)
    dst = Path(dst_path)
    if str(src).lower() == str(dst).lower() and os.name == 'nt':
        if str(src) == str(dst):
            return True
        tmp = src.parent / f"__sqtmp_{uuid.uuid4().hex[:8]}_{dst.name}"
        os.rename(src, tmp)
        os.rename(tmp, dst)
        return True
    if str(src) == str(dst):
        return True
    if dst.exists():
        return False
    os.rename(src, dst)
    return True

def get_relative_path_from_root(root_dir, full_path):
    try:
        return Path(full_path).resolve().relative_to(Path(root_dir).resolve()).as_posix()
    except Exception:
        return Path(full_path).name

def invoke_rename_undo():
    batches = read_rename_undo_batches()
    if not batches:
        print_color("\n  Nessuna rinomina precedente da annullare in questa cartella.", YELLOW)
        wait_enter()
        return

    last = batches[-1]
    items = last.get('Items', [])
    src_root = Path(cfg['SourceDir'])

    clear_screen()
    write_box_top()
    write_box_line("A N N U L L A   U L T I M A   R I N O M I N A", align="Center", color=YELLOW)
    write_box_sep()
    write_box_line(f"  Lotto del   : {last.get('Timestamp', '')}")
    write_box_line(f"  Head / Tail : '{last.get('Head', '')}' / '{last.get('Tail', '')}'", color=GRAY)
    write_box_line(f"  File        : {len(items)} elementi (inclusi eventuali sidecar)")
    write_box_sep()

    ready = []
    missing = 0
    conflicts = 0
    for it in items:
        cur_full = src_root / it['NewRel']
        orig_full = src_root / it['OldRel']
        if not cur_full.is_file():
            missing += 1
        elif _path_key(cur_full) != _path_key(orig_full) and orig_full.exists():
            conflicts += 1
        else:
            ready.append({'CurFull': cur_full, 'OrigFull': orig_full, 'NewRel': it['NewRel'], 'OldRel': it['OldRel']})

    for i, r in enumerate(ready):
        if i >= 15:
            write_box_line(f"  ... e altri {len(ready) - i} file", color=GRAY)
            break
        write_box_line(f"  {r['NewRel']}", color=GRAY)
        write_box_line(f"    -> {r['OldRel']}", color=GREEN)
    if missing > 0:
        write_box_line(f"  Mancanti (gia' spostati/rinominati): {missing}", color=YELLOW)
    if conflicts > 0:
        write_box_line(f"  Conflitti (destinazione occupata)   : {conflicts}", color=RED)
    write_box_bottom()

    if not ready:
        print_color("\n  Nessun file ripristinabile.", YELLOW)
        wait_enter()
        return

    ans = read_box_prompt(f"Ripristinare {len(ready)} file ai nomi originali? (s/n)").lower()
    if ans not in ('s', 'si', 'y', 'yes'):
        return

    restored = 0
    failed = 0
    for r in reversed(ready):
        try:
            if safe_rename_file(r['CurFull'], r['OrigFull']):
                restored += 1
            else:
                failed += 1
        except Exception:
            failed += 1

    if failed == 0 and missing == 0 and conflicts == 0:
        write_rename_undo_batches(batches[:-1])

    print_color(f"\n  Ripristinati: {restored}  |  Errori: {failed}", YELLOW if failed > 0 else GREEN)
    wait_enter()

def show_bulk_rename():
    if not cfg.get('SourceDir') or not os.path.isdir(cfg['SourceDir']):
        print_color("\n  Seleziona prima una cartella sorgente con [1].", YELLOW)
        wait_enter()
        return

    undo_batches = read_rename_undo_batches()
    clear_screen()
    write_box_top()
    write_box_line("R I N O M I N A   F I L E   I N   M A S S A", align="Center", color=CYAN)
    write_box_sep()
    write_box_line(f"  Cartella : {cfg['SourceDir']}")
    write_box_line(f"  Sottocartelle : {format_on_off(bool(cfg['Recurse']))}", color=GRAY)
    write_box_sep()
    write_box_line("  Seleziona i file da rinominare (i sidecar .SRT/.XML/.XMP seguono automaticamente):", color=CYAN)
    write_box_line("   [1] Solo VIDEO  (default)")
    write_box_line("   [2] Solo FOTO")
    write_box_line("   [3] VIDEO + FOTO")
    write_box_line("   [4] Solo AUDIO")
    write_box_line("   [5] Tutti i file nella cartella")
    if undo_batches:
        last_ts = undo_batches[-1].get('Timestamp', '')
        write_box_line(f"   [U] Annulla ultima rinomina  (lotto del {last_ts})", color=YELLOW)
    write_box_line("   [0] Torna al menu", color=GRAY)
    write_box_bottom()

    sc_choice = read_box_prompt("Scelta [1]").upper()
    if sc_choice == '0':
        return
    if sc_choice == 'U' and undo_batches:
        invoke_rename_undo()
        return

    scope_map = {'2': ('photo', 'Foto'), '3': ('media', 'Video + Foto'), '4': ('audio', 'Audio'), '5': ('all', 'Tutti i file')}
    scope, scope_label = scope_map.get(sc_choice, ('video', 'Video'))

    files = get_rename_target_files(scope)
    if not files:
        print_color(f"\n  Nessun file trovato per lo scope '{scope_label}'.", YELLOW)
        wait_enter()
        return

    head = str(cfg.get('RenameHead') or '')
    tail = str(cfg.get('RenameTail') or '')
    cutoff = int(cfg.get('RenameDayCutoffHour') or 0)
    edit_inputs = True
    show_all = False

    while True:
        if edit_inputs:
            clear_screen()
            write_box_top()
            write_box_line("R I N O M I N A   M A S S I V A   -   T E M P L A T E", align="Center", color=CYAN)
            write_box_sep()
            write_box_line(f"  File trovati ({scope_label}): {len(files)}")
            write_box_sep()
            write_box_line("  Segnaposto dinamici (data rilevata da nome -> EXIF/ffprobe -> file):", color=CYAN)
            write_box_line("   {data} -> 8 ago 2026    {data0} -> 08 ago 2026    {mese} -> ago")
            write_box_line("   {YYYY-MM-DD} -> 2026-08-08   {DD-MM-YYYY} -> 08-08-2026   {YYYYMMDD}")
            write_box_line("   {YYYY} {MM} {DD} {D}    {HH-mm} {HHmmss}    {n} {nn} {nnn}")
            write_box_sep()
            write_box_line("  Esempio SD vacanza (le graffe extra restano letterali):", color=CYAN)
            write_box_line("   Head: Croatia {{data}} -   =>  Croatia {8 ago 2026} - DJI_20260808...MP4", color=GREEN)
            write_box_line("  Invio = mantieni valore tra [..]  |  '-' = svuota", color=GRAY)
            write_box_bottom()

            try:
                in_head = input(f"\n  Head (prefisso) ['{head}']: ")
            except (EOFError, KeyboardInterrupt):
                return
            if in_head == '-':
                head = ''
            elif in_head != '':
                head = in_head

            try:
                in_tail = input(f"  Tail (suffisso prima dell'estensione) ['{tail}']: ")
            except (EOFError, KeyboardInterrupt):
                return
            if in_tail == '-':
                tail = ''
            elif in_tail != '':
                tail = in_tail

            if not head and not tail:
                print_color("\n  Sia Head sia Tail sono vuoti: nessuna rinomina impostata.", YELLOW)
                wait_enter()
                return
            edit_inputs = False

        print_color("\n  Analisi date e costruzione anteprima...", GRAY)
        plan = build_rename_plan(files, head, tail, cutoff)

        clear_screen()
        write_box_top()
        write_box_line("A N T E P R I M A   R I N O M I N A   (DRY-RUN)", align="Center", color=CYAN)
        write_box_sep()
        write_box_line(f"  Scope       : {scope_label} ({len(files)} file)")
        write_box_line(f"  Head / Tail : '{head}' / '{tail}'")
        cut_txt = "0 (mezzanotte standard)" if cutoff == 0 else f"{cutoff} (00:00..{cutoff-1}:59 -> giorno precedente)"
        write_box_line(f"  Cambio giorno: ore {cut_txt}", color=GRAY)
        ds = plan['DateSources']
        write_box_line(f"  Sorgente date: nome={ds['nome']}, metadati={ds['meta']}, file={ds['file']}", color=GRAY)
        day_parts = [f"{v['Label']} ({v['Count']})" for v in plan['DayCounts'].values()]
        write_box_line(f"  Giorni ({len(plan['DayCounts'])}) : {' | '.join(day_parts)}", color=CYAN)
        write_box_sep()
        write_box_line(
            f"  Da rinominare: {plan['OkCount']}  |  Sidecar abbinati: {plan['SidecarCount']}  |  Gia' rinominati: {plan['AlreadyCount']}  |  Conflitti: {plan['ConflictCount']}",
            color=YELLOW if plan['ConflictCount'] > 0 else GREEN
        )
        if plan['AnySanitized']:
            write_box_line("  Nota: caratteri non validi (\\ / : * ? \" < > |) sostituiti con '-'", color=YELLOW)
        write_box_sep()

        max_preview = len(plan['Rows']) if show_all else 15
        for i, row in enumerate(plan['Rows']):
            if i >= max_preview:
                write_box_line(f"  ... e altri {len(plan['Rows']) - i} file (premi [t] per mostrare tutti)", color=GRAY)
                break
            if row['Status'] == 'OK':
                write_box_line(f"  [{row['DateSource']}] {row['OldName']}", color=GRAY)
                write_box_line(f"     -> {row['NewName']}", color=GREEN)
                if row['Sidecars']:
                    sc_names = ', '.join(sc['NewName'] for sc in row['Sidecars'])
                    write_box_line(f"     + sidecar: {sc_names}", color=CYAN)
            elif row['Status'] == 'GIA RINOMINATO':
                write_box_line(f"  [GIA' RINOMINATO] {row['OldName']}", color=GRAY)
            elif row['Status'] == 'CONFLITTO':
                write_box_line(f"  [CONFLITTO] {row['OldName']} -> {row['NewName']}", color=RED)
            else:
                write_box_line(f"  [INVARIATO] {row['OldName']}", color=GRAY)
        write_box_bottom()

        pad = get_box_pad()
        print_color(f"\n{pad}[s] Applica  [m] Modifica head/tail  [g] Ora cambio giorno  [t] Tutti  [n] Annulla", CYAN)
        act = read_box_prompt("Azione").lower()

        if act == 'm':
            edit_inputs = True
            continue
        elif act == 'g':
            cutoff = read_int_range('Ora cambio giorno (0=mezzanotte, es. 4 = fino alle 03:59 nel giorno prec.)', cutoff, 0, 12)
            continue
        elif act == 't':
            show_all = not show_all
            continue
        elif act in ('n', 'q', '0', ''):
            return
        elif act in ('s', 'si', 'y', 'yes'):
            if plan['OkCount'] == 0:
                print_color("\n  Nessun file da rinominare.", YELLOW)
                wait_enter()
                return

            done = 0
            done_sidecars = 0
            errors = 0
            undo_items = []
            for row in plan['Rows']:
                if row['Status'] != 'OK':
                    continue
                try:
                    if safe_rename_file(row['OldFull'], row['NewFull']):
                        done += 1
                        undo_items.append({
                            'OldRel': get_relative_path_from_root(cfg['SourceDir'], row['OldFull']),
                            'NewRel': get_relative_path_from_root(cfg['SourceDir'], row['NewFull']),
                        })
                        for sc in row['Sidecars']:
                            try:
                                if safe_rename_file(sc['OldFull'], sc['NewFull']):
                                    done_sidecars += 1
                                    undo_items.append({
                                        'OldRel': get_relative_path_from_root(cfg['SourceDir'], sc['OldFull']),
                                        'NewRel': get_relative_path_from_root(cfg['SourceDir'], sc['NewFull']),
                                    })
                            except Exception:
                                errors += 1
                    else:
                        errors += 1
                except Exception:
                    errors += 1

            if undo_items:
                batches = read_rename_undo_batches()
                batches.append({
                    'Timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    'Head': head,
                    'Tail': tail,
                    'Items': undo_items,
                })
                write_rename_undo_batches(batches)

            cfg['RenameHead'] = head
            cfg['RenameTail'] = tail
            cfg['RenameDayCutoffHour'] = cutoff
            save_config()

            print_color(f"\n  Completato! Rinominati: {done} file (+ {done_sidecars} sidecar)  |  Errori: {errors}", YELLOW if errors > 0 else GREEN)
            print_color(f"  Undo disponibile dal menu [14] -> [U] (salvato in {RENAME_UNDO_FILENAME}).", GRAY)
            wait_enter()
            return

# ----------------------------------------------------------------------------
#  UPLOAD YOUTUBE ([15]) - wrapper isolato su porjo/youtubeuploader
# ----------------------------------------------------------------------------
YT_DEFAULT_EXTS = {'.mp4', '.mov', '.mkv', '.avi', '.m4v', '.webm'}
YT_LOG_FILENAME = 'youtube_uploads.csv'
YT_LOG_COLS = ['Timestamp', 'File', 'RelativePath', 'Title', 'Privacy', 'Status', 'VideoId', 'Url', 'Note']

def get_yt_video_files(target_dir, is_source_root):
    if not target_dir or not os.path.isdir(target_dir):
        return []
    tpath = Path(target_dir)
    exts = set(YT_DEFAULT_EXTS)
    for e in cfg.get('Extensions', []):
        le = str(e).lower()
        if le:
            exts.add(le)
    excl = get_rename_exclude_dirs() if is_source_root else []
    iterator = tpath.rglob('*') if cfg.get('Recurse') else tpath.iterdir()
    files = []
    for f in iterator:
        if not f.is_file():
            continue
        if f.suffix.lower() == '.part':
            continue
        if f.suffix.lower() not in exts:
            continue
        if excl and any(is_under(f, d) for d in excl):
            continue
        files.append(f)
    files.sort()
    return files

def get_yt_upload_target():
    src_dir = str(cfg.get('SourceDir') or '').strip()
    out_dir = get_out_dir()
    mode = str(cfg.get('YtSourceMode') or 'auto').lower()
    if mode not in ('auto', 'out', 'source'):
        mode = 'auto'
    if mode == 'out':
        return {'Dir': out_dir, 'Kind': 'out', 'Exists': bool(out_dir and os.path.isdir(out_dir))}
    if mode == 'source':
        return {'Dir': src_dir, 'Kind': 'source', 'Exists': bool(src_dir and os.path.isdir(src_dir))}
    if out_dir and os.path.isdir(out_dir):
        if get_yt_video_files(out_dir, False):
            return {'Dir': out_dir, 'Kind': 'out', 'Exists': True}
    return {'Dir': src_dir, 'Kind': 'source', 'Exists': bool(src_dir and os.path.isdir(src_dir))}

def expand_yt_template(template, file_path, index):
    if not template:
        return ''
    p = Path(file_path)
    dt, _src, has_time = get_file_media_date(p)
    cutoff = int(cfg.get('RenameDayCutoffHour') or 0)
    if cutoff > 0 and has_time and dt.hour < cutoff:
        dt = dt - timedelta(days=1)
    expanded = expand_rename_template(template, dt, index)
    expanded = expanded.replace('{nome}', p.stem).replace('{file}', p.name)
    return expanded.strip()

def read_yt_upload_log(target_dir):
    done_map = {}
    if not target_dir:
        return done_map
    log_path = Path(target_dir) / YT_LOG_FILENAME
    if not log_path.is_file():
        return done_map
    try:
        with open(log_path, 'r', encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            for r in reader:
                if not r:
                    continue
                if str(r.get('Status') or '').strip().upper() != 'OK':
                    continue
                rel = str(r.get('RelativePath') or r.get('File') or '').strip()
                if not rel:
                    continue
                key = rel.replace('\\', '/').lower()
                done_map[key] = r
    except Exception:
        pass
    return done_map

def append_yt_upload_log(target_dir, row):
    if not target_dir or not row:
        return
    log_path = os.path.join(target_dir, YT_LOG_FILENAME)
    append_batch_log_row(log_path, YT_LOG_COLS, row)

def invoke_youtube_upload(exe_path, file_path, title, description, privacy, secrets_path, token_path, playlist_ids='', rate_limit_kbps=0, notify=False):
    p = Path(file_path)
    if not str(title or '').strip():
        title = p.stem
    tok_parent = Path(token_path).parent
    if tok_parent and not tok_parent.exists():
        tok_parent.mkdir(parents=True, exist_ok=True)
    if os.name != 'nt' and not os.access(exe_path, os.X_OK):
        try:
            os.chmod(exe_path, os.stat(exe_path).st_mode | 0o111)
        except Exception:
            pass

    fd, meta_out = tempfile.mkstemp(prefix='squeeze_yt_', suffix='.json')
    os.close(fd)
    notify_str = 'true' if notify else 'false'
    cmd = [
        exe_path,
        '-filename', str(file_path),
        '-title', title,
        '-description', description,
        '-privacy', privacy,
        '-secrets', secrets_path,
        '-cache', token_path,
        f'-notify={notify_str}',
        '-metaJSONout', meta_out,
    ]
    if playlist_ids:
        for raw_pl in str(playlist_ids).split(','):
            pl = raw_pl.strip()
            if pl:
                cmd.extend(['-playlistID', pl])
    if int(rate_limit_kbps or 0) > 0:
        cmd.extend(['-ratelimit', str(int(rate_limit_kbps))])

    vid = ''
    url = ''
    exit_code = 1
    try:
        res = subprocess.run(cmd)
        exit_code = res.returncode
        if os.path.isfile(meta_out):
            try:
                with open(meta_out, 'r', encoding='utf-8-sig') as mf:
                    raw_txt = mf.read().strip()
                if raw_txt:
                    meta = json.loads(raw_txt)
                    vid = str(meta.get('id') or meta.get('Id') or '').strip()
                    if vid:
                        url = f"https://youtu.be/{vid}"
            except Exception:
                pass
    finally:
        if os.path.isfile(meta_out):
            try:
                os.remove(meta_out)
            except Exception:
                pass

    return {
        'Success': (exit_code == 0),
        'ExitCode': exit_code,
        'VideoId': vid,
        'Url': url,
    }

def show_youtube_upload():
    global yt_uploader_exe
    if not cfg.get('SourceDir') or not os.path.isdir(cfg['SourceDir']):
        print_color("\n  Seleziona prima una cartella sorgente con [1].", YELLOW)
        wait_enter()
        return

    force_reupload = False
    while True:
        yt_uploader_exe = resolve_yt_uploader()
        secrets_path = resolve_yt_secrets(yt_uploader_exe)
        token_path = resolve_yt_token(secrets_path)
        target = get_yt_upload_target()
        is_src_root = (target['Kind'] == 'source')
        videos = get_yt_video_files(target['Dir'], is_src_root)
        done_map = read_yt_upload_log(target['Dir'])

        pending = []
        already_count = 0
        for v in videos:
            rel = get_relative_path_from_root(target['Dir'], str(v))
            key = rel.replace('\\', '/').lower()
            if (not force_reupload) and (key in done_map):
                already_count += 1
            else:
                pending.append(v)

        clear_screen()
        write_box_top()
        write_box_line("C A R I C A M E N T O   Y O U T U B E   (youtubeuploader)", align="Center", color=CYAN)
        write_box_sep()

        if yt_uploader_exe:
            ver_txt = f"v{yt_uploader_ver} " if yt_uploader_ver else ''
            write_box_badged_line('Binario', 'OK', GREEN, f"{ver_txt}{yt_uploader_exe}", detail_color=RESET)
        else:
            hint_bin = 'youtubeuploader.exe' if os.name == 'nt' else 'youtubeuploader'
            write_box_badged_line('Binario', 'MANCANTE', RED, f"Metti {hint_bin} in tools/youtube/ (o imposta [C])", detail_color=YELLOW)

        if secrets_path:
            write_box_badged_line('Secrets', 'OK', GREEN, secrets_path, detail_color=RESET)
        else:
            write_box_badged_line('Secrets', 'MANCANTE', RED, "Metti client_secrets.json in tools/youtube/ (o imposta [C])", detail_color=YELLOW)

        if os.path.isfile(token_path):
            try:
                tok_dt = datetime.fromtimestamp(os.path.getmtime(token_path)).strftime('%Y-%m-%d %H:%M')
            except Exception:
                tok_dt = ''
            write_box_badged_line('Token', 'PRESENTE', GREEN, f"{token_path} ({tok_dt})", detail_color=GRAY)
        else:
            write_box_badged_line('Token', 'DA CREARE', YELLOW, f"Verra' generato via browser al primo upload ({token_path})", detail_color=GRAY)

        mode_map = {'out': 'Solo OutDir', 'source': 'Solo SourceDir', 'auto': 'Auto (OutDir -> SourceDir)'}
        src_mode_lbl = mode_map.get(cfg['YtSourceMode'], 'Auto (OutDir -> SourceDir)')
        target_lbl = 'OutDir' if target['Kind'] == 'out' else 'SourceDir'
        write_box_badged_line('Sorgente', target_lbl, CYAN if target['Exists'] else YELLOW, f"{target['Dir']} ({len(videos)} video, {len(pending)} da caricare)", detail_color=RESET)

        write_box_sep()
        write_box_line(f"   [S] Modalita' sorgente  : {src_mode_lbl}")
        write_box_line(f"   [T] Template titolo     : {cfg['YtTitleTemplate']}")
        if videos:
            sample_title = expand_yt_template(cfg['YtTitleTemplate'], videos[0], 1)
            write_box_line(f"       Anteprima (1o file) : {sample_title}", color=GREEN)
        desc_show = cfg['YtDescription'] if cfg['YtDescription'] else '(vuota)'
        write_box_line(f"   [D] Template descrizione: {desc_show}")
        write_box_line(f"   [P] Privacy             : {cfg['YtPrivacy']}", color=YELLOW if cfg['YtPrivacy'] == 'public' else RESET)
        pl_show = cfg['YtPlaylistId'] if str(cfg['YtPlaylistId']).strip() else '(nessuna)'
        write_box_line(f"   [L] Playlist ID         : {pl_show}")
        rate_show = f"{cfg['YtRateLimitKbps']} Kbps" if int(cfg['YtRateLimitKbps']) > 0 else 'Illimitato'
        write_box_line(f"   [B] Limite banda        : {rate_show}   |   [W] Pausa tra upload: {cfg['YtDelaySec']}s")
        write_box_line(f"   [N] Notifica iscritti   : {format_on_off(bool(cfg['YtNotify']))}   |   [F] Forza re-upload: {format_on_off(force_reupload)}")
        write_box_line("   [C] Configura percorsi (binario / client_secrets.json / request.token)", color=GRAY)
        write_box_line("   [X] Elimina request.token (forza nuovo login OAuth)", color=YELLOW)
        write_box_sep()
        can_run = bool(pending and yt_uploader_exe and secrets_path)
        write_box_two_col(f"   [A] Avvia upload ({len(pending)} video)", "[0] Salva e torna  ", left_color=GREEN if can_run else GRAY, right_color=CYAN)
        write_box_bottom()

        ch = read_box_prompt("Scelta").upper()
        if ch == 'S':
            nxt = {'auto': 'out', 'out': 'source', 'source': 'auto'}
            cfg['YtSourceMode'] = nxt.get(cfg['YtSourceMode'], 'auto')
            save_config()
        elif ch == 'T':
            print_color("\n  Segnaposto: {nome}, {file}, {data}, {data0}, {YYYY-MM-DD}, {DD-MM-YYYY}, {nn}", CYAN)
            val = read_default('Template titolo', cfg['YtTitleTemplate'])
            if str(val).strip():
                cfg['YtTitleTemplate'] = val
                save_config()
        elif ch == 'D':
            print_color("\n  Segnaposto: {nome}, {file}, {data}, {YYYY-MM-DD}, {nn}  |  '-' = svuota", CYAN)
            try:
                in_desc = input(f"  Template descrizione [{cfg['YtDescription']}]: ")
            except (EOFError, KeyboardInterrupt):
                continue
            if in_desc == '-':
                cfg['YtDescription'] = ''
            elif in_desc != '':
                cfg['YtDescription'] = in_desc
            save_config()
        elif ch == 'P':
            pv = read_default('Privacy (private/unlisted/public)', cfg['YtPrivacy']).lower()
            if pv in ('private', 'unlisted', 'public'):
                cfg['YtPrivacy'] = pv
                save_config()
        elif ch == 'L':
            try:
                in_pl = input(f"  Playlist ID (separati da virgola, '-' = svuota) [{cfg['YtPlaylistId']}]: ")
            except (EOFError, KeyboardInterrupt):
                continue
            if in_pl == '-':
                cfg['YtPlaylistId'] = ''
            elif in_pl.strip():
                cfg['YtPlaylistId'] = in_pl.strip()
            save_config()
        elif ch == 'B':
            cfg['YtRateLimitKbps'] = read_int_range('Limite banda Kbps (0 = illimitato)', int(cfg['YtRateLimitKbps']), 0, 1000000)
            save_config()
        elif ch == 'W':
            cfg['YtDelaySec'] = read_int_range('Pausa tra upload (secondi)', int(cfg['YtDelaySec']), 0, 600)
            save_config()
        elif ch == 'N':
            cfg['YtNotify'] = not bool(cfg['YtNotify'])
            save_config()
        elif ch == 'F':
            force_reupload = not force_reupload
        elif ch == 'C':
            print_color("\n  Invio = mantieni attuale  |  '-' = torna ad auto-detect", CYAN)
            try:
                p1 = input(f"  Percorso youtubeuploader [{cfg['YtUploaderPath']}]: ").strip().strip('"').strip("'")
                if p1 == '-': cfg['YtUploaderPath'] = ''
                elif p1: cfg['YtUploaderPath'] = p1
                p2 = input(f"  Percorso client_secrets.json [{cfg['YtSecretsPath']}]: ").strip().strip('"').strip("'")
                if p2 == '-': cfg['YtSecretsPath'] = ''
                elif p2: cfg['YtSecretsPath'] = p2
                p3 = input(f"  Percorso request.token [{cfg['YtTokenPath']}]: ").strip().strip('"').strip("'")
                if p3 == '-': cfg['YtTokenPath'] = ''
                elif p3: cfg['YtTokenPath'] = p3
            except (EOFError, KeyboardInterrupt):
                continue
            save_config()
        elif ch == 'X':
            if os.path.isfile(token_path):
                try:
                    ans = input(f"  Eliminare {token_path}? (s/N): ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    continue
                if ans in ('s', 'si', 'y', 'yes'):
                    try:
                        os.remove(token_path)
                        print_color("  Token rimosso: al prossimo upload verra' richiesto il login OAuth nel browser.", GREEN)
                    except Exception as ex:
                        print_color(f"  Errore rimozione token: {ex}", RED)
                    wait_enter()
            else:
                print_color("  Nessun request.token trovato da eliminare.", YELLOW)
                wait_enter()
        elif ch == 'A':
            if not yt_uploader_exe:
                print_color("\n  ERRORE: youtubeuploader non trovato. Mettilo in tools/youtube/ o imposta [C].", RED)
                wait_enter()
                continue
            if not secrets_path:
                print_color("\n  ERRORE: client_secrets.json non trovato. Mettilo in tools/youtube/ o imposta [C].", RED)
                wait_enter()
                continue
            if not pending:
                print_color(f"\n  Nessun video da caricare (trovati {len(videos)}, gia' caricati {already_count}).", YELLOW)
                wait_enter()
                continue

            print_color(f"\n  Coda upload ({len(pending)} video, {already_count} saltati da {YT_LOG_FILENAME}):", CYAN)
            pv_limit = min(10, len(pending))
            for idx in range(pv_limit):
                pv_title = expand_yt_template(cfg['YtTitleTemplate'], pending[idx], idx + 1)
                print(f"   {idx + 1:2d}. {pending[idx].name}  ->  \"{pv_title}\"")
            if len(pending) > pv_limit:
                print_color(f"   ... e altri {len(pending) - pv_limit} file.", GRAY)
            if not os.path.isfile(token_path):
                print_color("\n  Nota: primo login OAuth - youtubeuploader aprira' il browser (porta locale 8080).", YELLOW)
            try:
                confirm = input(f"\n  Confermi il caricamento su YouTube ({cfg['YtPrivacy']})? (s/N): ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                continue
            if confirm not in ('s', 'si', 'y', 'yes'):
                print_color("  Upload annullato.", GRAY)
                wait_enter()
                continue

            ok_count = 0
            err_count = 0
            uploaded_urls = []
            for idx, vf in enumerate(pending):
                rel_path = get_relative_path_from_root(target['Dir'], str(vf))
                v_title = expand_yt_template(cfg['YtTitleTemplate'], vf, idx + 1)
                v_desc = expand_yt_template(cfg['YtDescription'], vf, idx + 1)

                print()
                write_centered_progress(idx + 1, len(pending), vf.name)
                print_color(f"  Titolo : {v_title}", CYAN)

                res = invoke_youtube_upload(
                    yt_uploader_exe,
                    str(vf),
                    v_title,
                    v_desc,
                    cfg['YtPrivacy'],
                    secrets_path,
                    token_path,
                    playlist_ids=cfg['YtPlaylistId'],
                    rate_limit_kbps=int(cfg['YtRateLimitKbps']),
                    notify=bool(cfg['YtNotify']),
                )

                ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                if res['Success']:
                    ok_count += 1
                    if res['Url']:
                        uploaded_urls.append(f"{vf.name} -> {res['Url']}")
                    url_suffix = f" ({res['Url']})" if res['Url'] else ''
                    print_color(f"  OK: {vf.name}{url_suffix}", GREEN)
                    append_yt_upload_log(target['Dir'], {
                        'Timestamp': ts,
                        'File': vf.name,
                        'RelativePath': rel_path,
                        'Title': v_title,
                        'Privacy': cfg['YtPrivacy'],
                        'Status': 'OK',
                        'VideoId': res['VideoId'],
                        'Url': res['Url'],
                        'Note': '',
                    })
                else:
                    err_count += 1
                    print_color(f"  ERRORE: {vf.name} (exit code {res['ExitCode']})", RED)
                    append_yt_upload_log(target['Dir'], {
                        'Timestamp': ts,
                        'File': vf.name,
                        'RelativePath': rel_path,
                        'Title': v_title,
                        'Privacy': cfg['YtPrivacy'],
                        'Status': 'ERRORE',
                        'VideoId': '',
                        'Url': '',
                        'Note': f"exit code {res['ExitCode']}",
                    })

                if idx < len(pending) - 1 and int(cfg['YtDelaySec']) > 0:
                    print_color(f"  Pausa {cfg['YtDelaySec']}s...", GRAY)
                    time.sleep(int(cfg['YtDelaySec']))

            print_color("\n  ============================================================", CYAN)
            print_color(f"  Riepilogo upload: {ok_count} OK  |  {err_count} errori  |  Log: {os.path.join(target['Dir'], YT_LOG_FILENAME)}", YELLOW if err_count > 0 else GREEN)
            for u in uploaded_urls:
                print_color(f"   - {u}", GRAY)
            wait_enter()
        elif ch == '0':
            save_config()
            return

def show_settings_menu():
    while True:
        clear_screen()
        write_box_top()
        write_box_line("I M P O S T A Z I O N I", align="Center", color=CYAN)
        write_box_sep()

        write_box_line("  VIDEO", color=CYAN)
        write_box_line(f"   [1] Encoder scelto        : {cfg['Encoder']}  (auto | nvenc | qsv | x265)")
        write_box_line(f"   [2] Qualita' NVENC (CQ)   : {cfg['NvencCq']}  (24 archivio, 21 sicuro, 27 compatto)")
        write_box_line(f"   [3] Preset NVENC          : {cfg['NvencPreset']}  (p1 piu' veloce ... p7 piu' lento HQ)")
        write_box_line(f"   [4] Qualita' QSV          : {cfg['QsvQuality']}  (24 archivio, 21 sicuro, 27 compatto)")
        write_box_line(f"   [5] Qualita' x265 (CRF)   : {cfg['X265Crf']}  (20 archivio, 18 sicuro, 22 compatto)")
        write_box_line(f"   [6] Preset x265           : {cfg['X265Preset']}")
        write_box_line(f"   [7] Soglia VMAF           : {cfg['VmafThreshold']}")
        write_box_line(f"   [8] Precisione VMAF       : 1 frame ogni {cfg['VmafSubsample']}")
        write_box_line(f"   [9] Retry automatico      : {format_on_off(cfg['AutoRetry'])}  (max {cfg['MaxRetries']} tentativi)")
        if cfg['LutEnabled'] and cfg['LutPath']:
            lut_sum = f"ON ({os.path.basename(cfg['LutPath'])})"
        elif cfg['LutEnabled']:
            lut_sum = "ON (nessun file!)"
        else:
            lut_sum = "OFF"
        write_box_line(f"   [T] LUT 3D (.cube)        : {lut_sum}", color=YELLOW if cfg['LutEnabled'] else RESET)
        write_box_line(f"   [U] Interpolazione LUT    : {cfg['LutInterp']}  (tetrahedral | trilinear | pyramid | prism)")
        write_box_line(f"   [V] Qualita' Master LUT   : QSV {cfg['MasterQsvQuality']} | NVENC CQ {cfg['MasterNvencCq']} | x265 CRF {cfg['MasterX265Crf']}")
        write_box_line(f"   [W] Verifica VMAF Master  : {format_on_off(cfg['MasterVerify'])}  (verifica qualita' nella voce [12])")
        write_box_line(f"   [X] Output 10-bit (8->10) : {format_on_off(cfg['Force10Bit'])}  (riduce banding su notturni/8-bit)")
        write_box_line(f"   [Y] Modello VMAF 4K auto  : {format_on_off(cfg['VmafAuto4k'])}  (usa vmaf_4k_v0.6.1 su video >= 4K)")
        write_box_line(f"   [Z] VMAF rapido a finestre: {format_on_off(cfg['VmafFastSample'])}  (3x10s su clip > 45s)")

        write_box_line("  FOTO (JPEG)", color=CYAN)
        write_box_line(f"   [G] Qualita' foto (JPEG)  : {cfg['PhotoQuality']}  (90 archivio; piu' basso = piu' piccolo)")
        write_box_line(f"   [H] Soglia SSIM foto      : {cfg['PhotoSsim']:.3f}")
        write_box_line(f"   [I] JPEG progressivo      : {format_on_off(cfg['PhotoProgressive'])}")
        write_box_line(f"   [J] Verifica foto         : {format_on_off(cfg['PhotoVerify'])}  (SSIM + confronto metadati)")

        a_spec = get_audio_format_spec(cfg['AudioFormat'])
        a_lay_txt = 'Artista/Album (aggregato)' if cfg['AudioLayout'] == 'artist_album' else 'mirror (specchia cartelle)'
        write_box_line("  AUDIO (Opus focus • M4A / AAC / MP3 • musNav)", color=CYAN)
        write_box_line(f"   [C] Audio video           : {cfg['AudioMode']}  (auto: PCM->AAC, altri in copia)")
        write_box_line(f"   [D] Bitrate AAC video     : {cfg['AacBitrate']} kb/s")
        write_box_line(f"   [Q] Formato audio [10]    : {cfg['AudioFormat']}  ({a_spec['Label']} • opus | m4a | aac | mp3)")
        write_box_line(f"   [K] Bitrate audio [10]    : {cfg['OpusBitrate']} kb/s (VBR per Opus)")
        write_box_line(f"   [R] Organizzazione audio  : {a_lay_txt}")
        write_box_line(f"   [L] Copertina audio       : {format_on_off(cfg['OpusCover'])}  (cover.jpeg in ogni cartella album)")

        write_box_line("  GENERALE E SOTTOCARTELLE", color=CYAN)
        write_box_line(f"   [A] Includi sottocartelle : {format_on_off(cfg['Recurse'])}")
        write_box_line(f"   [B] Sovrascrivi output    : {format_on_off(cfg['Overwrite'])}")
        write_box_line(f"   [O] Elimina originali     : {format_on_off(cfg['DeleteOriginals'])}  (dopo conversione riuscita)")
        write_box_line(f"   [M] Conserva date file    : {format_on_off(cfg['PreserveDates'])}")
        out_str = cfg['OutDir'] if cfg['OutDir'] else '<sorgente>/out'
        write_box_line(f"   [N] Cartella output       : {out_str}")
        write_box_line(f"   [E] xvYCC -> bt709 (Sony) : {format_on_off(cfg['NormalizeXvYCC'])}  (solo etichetta colore)")
        write_box_line(f"   [F] Copia XML/SRT/XMP     : {format_on_off(cfg['CopySidecars'])}")

        write_box_line("  PRESET E USCITA", color=CYAN)
        write_box_line("   [P] Preset rapidi (Sicuro / Archivio / Compatto)", color=YELLOW)
        write_box_line("   [0] Salva e torna al menu principale", color=CYAN)
        write_box_bottom()
        
        c = read_box_prompt("Scelta").upper()
        if c == '1':
            enc = read_default('Encoder (auto/nvenc/qsv/x265)', cfg['Encoder'])
            cfg['Encoder'] = enc if enc in ['nvenc', 'qsv', 'x265'] else 'auto'
        elif c == '2':
            cfg['NvencCq'] = read_int_range('Qualita NVENC (CQ)', cfg['NvencCq'], 10, 40)
        elif c == '3':
            p = read_default('Preset NVENC (p1 p2 p3 p4 p5 p6 p7)', cfg['NvencPreset'])
            if p in ['p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7']:
                cfg['NvencPreset'] = p
        elif c == '4':
            cfg['QsvQuality'] = read_int_range('Qualita QSV', cfg['QsvQuality'], 10, 40)
        elif c == '5':
            cfg['X265Crf'] = read_int_range('CRF x265', cfg['X265Crf'], 10, 35)
        elif c == '6':
            p = read_default('Preset x265 (ultrafast superfast veryfast faster fast medium slow slower)', cfg['X265Preset'])
            if p in ['ultrafast','superfast','veryfast','faster','fast','medium','slow','slower']:
                cfg['X265Preset'] = p
        elif c == '7':
            cfg['VmafThreshold'] = read_int_range('Soglia VMAF', cfg['VmafThreshold'], 80, 99)
        elif c == '8':
            cfg['VmafSubsample'] = read_int_range('Analizza 1 frame ogni N', cfg['VmafSubsample'], 1, 30)
        elif c == '9':
            cfg['AutoRetry'] = not cfg['AutoRetry']
            if cfg['AutoRetry']:
                cfg['MaxRetries'] = read_int_range('Tentativi massimi', cfg['MaxRetries'], 1, 5)
        elif c == 'T':
            select_lut()
        elif c == 'U':
            li = read_default('Interpolazione LUT (tetrahedral/trilinear/pyramid/prism/nearest)', cfg['LutInterp']).lower()
            if li in ('tetrahedral', 'trilinear', 'pyramid', 'prism', 'nearest'):
                cfg['LutInterp'] = li
        elif c == 'V':
            cfg['MasterQsvQuality'] = read_int_range('Master LUT - Qualita QSV (10-24)', cfg['MasterQsvQuality'], 10, 24)
            cfg['MasterNvencCq'] = read_int_range('Master LUT - Qualita NVENC CQ (10-24)', cfg['MasterNvencCq'], 10, 24)
            cfg['MasterX265Crf'] = read_int_range('Master LUT - Qualita x265 CRF (10-24)', cfg['MasterX265Crf'], 10, 24)
        elif c == 'W':
            cfg['MasterVerify'] = not bool(cfg.get('MasterVerify', True))
        elif c == 'X':
            cfg['Force10Bit'] = not bool(cfg.get('Force10Bit', True))
        elif c == 'Y':
            cfg['VmafAuto4k'] = not bool(cfg.get('VmafAuto4k', True))
        elif c == 'Z':
            cfg['VmafFastSample'] = not bool(cfg.get('VmafFastSample', True))
        elif c == 'A':
            cfg['Recurse'] = not cfg['Recurse']
        elif c == 'B':
            cfg['Overwrite'] = not cfg['Overwrite']
        elif c == 'O':
            cfg['DeleteOriginals'] = not cfg['DeleteOriginals']
        elif c == 'M':
            cfg['PreserveDates'] = not cfg['PreserveDates']
        elif c == 'N':
            r = input('Percorso output (vuoto = <sorgente>/out): ').strip().strip('"\'')
            cfg['OutDir'] = r
        elif c == 'C':
            am = read_default('Audio (auto/copy/aac)', cfg['AudioMode'])
            cfg['AudioMode'] = am if am in ['copy', 'aac'] else 'auto'
        elif c == 'D':
            cfg['AacBitrate'] = read_int_range('Bitrate AAC kb/s', cfg['AacBitrate'], 128, 512)
        elif c == 'E':
            cfg['NormalizeXvYCC'] = not cfg['NormalizeXvYCC']
        elif c == 'F':
            cfg['CopySidecars'] = not cfg['CopySidecars']
        elif c == 'G':
            cfg['PhotoQuality'] = read_int_range('Qualita foto', cfg['PhotoQuality'], 50, 98)
        elif c == 'H':
            r = read_default('Soglia SSIM (0.95-0.9999)', f"{cfg['PhotoSsim']:.4f}")
            try:
                d = float(r.replace(',', '.'))
                if 0.95 <= d < 1:
                    cfg['PhotoSsim'] = d
                else:
                    raise ValueError
            except ValueError:
                print_color('  Valore non valido.', YELLOW)
                time.sleep(1)
        elif c == 'I':
            cfg['PhotoProgressive'] = not cfg['PhotoProgressive']
        elif c == 'J':
            cfg['PhotoVerify'] = not cfg['PhotoVerify']
        elif c == 'Q':
            prev_af = cfg['AudioFormat']
            af = read_default('Formato audio (opus / m4a / aac / mp3)', cfg['AudioFormat']).lower()
            if af in ['opus', 'm4a', 'aac', 'mp3']:
                cfg['AudioFormat'] = af
                nsp = get_audio_format_spec(af)
                if af != prev_af and int(cfg['OpusBitrate']) not in nsp['Bitrates']:
                    cfg['OpusBitrate'] = nsp['DefaultBitrate']
        elif c == 'K':
            nsp = get_audio_format_spec(cfg['AudioFormat'])
            cfg['OpusBitrate'] = read_int_range(f"Bitrate audio kb/s ({'/'.join(str(b) for b in nsp['Bitrates'])})", cfg['OpusBitrate'], 32, 512)
        elif c == 'R':
            cfg['AudioLayout'] = 'mirror' if cfg['AudioLayout'] == 'artist_album' else 'artist_album'
        elif c == 'L':
            cfg['OpusCover'] = not cfg['OpusCover']
        elif c == 'P':
            print(" 1 = Sicuro   (NVENC CQ 21, QSV 21, x265 CRF 18, VMAF 97 | foto Q93, SSIM 0.993)")
            print(" 2 = Archivio (NVENC CQ 24, QSV 24, x265 CRF 20, VMAF 96 | foto Q90, SSIM 0.990)  <- consigliato")
            print(" 3 = Compatto (NVENC CQ 27, QSV 27, x265 CRF 22, VMAF 95 | foto Q85, SSIM 0.985)")
            p = input("Preset: ").strip()
            if p == '1':
                cfg['NvencCq'] = 21; cfg['QsvQuality'] = 21; cfg['X265Crf'] = 18; cfg['VmafThreshold'] = 97; cfg['PhotoQuality'] = 93; cfg['PhotoSsim'] = 0.993
            elif p == '2':
                cfg['NvencCq'] = 24; cfg['QsvQuality'] = 24; cfg['X265Crf'] = 20; cfg['VmafThreshold'] = 96; cfg['PhotoQuality'] = 90; cfg['PhotoSsim'] = 0.990
            elif p == '3':
                cfg['NvencCq'] = 27; cfg['QsvQuality'] = 27; cfg['X265Crf'] = 22; cfg['VmafThreshold'] = 95; cfg['PhotoQuality'] = 85; cfg['PhotoSsim'] = 0.985
        elif c == '0':
            save_config()
            return
            
        save_config()

def show_main_menu():
    while True:
        clear_screen()
        write_box_top()
        write_box_line("S Q U E E Z E   •   Media Compressor", align="Center", color=CYAN)
        write_box_line("Video HEVC (NVENC/QSV/x265) • Foto • Audio", align="Center", color=CYAN)
        write_box_sep()
        
        # Status badge 1: Cartella
        dir_txt = cfg['SourceDir'] if cfg['SourceDir'] else '(non selezionata: usa [1])'
        dir_badge = 'DIR' if cfg['SourceDir'] else 'NON IMPOSTATA'
        dir_col = GREEN if cfg['SourceDir'] else YELLOW
        write_box_badged_line('Cartella', dir_badge, dir_col, dir_txt, detail_color=RESET if cfg['SourceDir'] else YELLOW)

        # Status badge 2: Encoder
        enc = resolve_encoder()
        if enc == 'nvenc':
            enc_badge = 'GPU NVENC'
            enc_col = GREEN
            enc_detail = f"NVIDIA NVENC (CQ {cfg['NvencCq']}, preset {cfg['NvencPreset']})"
        elif enc == 'qsv':
            enc_badge = 'GPU QSV'
            enc_col = GREEN
            enc_detail = f"Intel QSV (qualita' {cfg['QsvQuality']})"
        elif enc == 'x265':
            enc_badge = 'CPU x265'
            enc_col = YELLOW
            enc_detail = f"x265 (CRF {cfg['X265Crf']}, preset {cfg['X265Preset']})"
        else:
            enc_badge = 'NESSUNO'
            enc_col = RED
            enc_detail = "Nessun encoder utilizzabile (controlla [6])"
        write_box_badged_line('Encoder', enc_badge, enc_col, enc_detail, detail_color=RESET)

        # Status badge 3: VMAF
        vmaf_badge = 'OK' if has_vmaf else 'NO'
        vmaf_col = GREEN if has_vmaf else RED
        vmaf_detail = f"Soglia {cfg['VmafThreshold']} • Retry auto {format_on_off(cfg['AutoRetry'])} (1 frame ogni {cfg['VmafSubsample']})" if has_vmaf else "libvmaf NON presente in ffmpeg (verifica video disattivata)"
        write_box_badged_line('VMAF', vmaf_badge, vmaf_col, vmaf_detail)

        # Status badge 4: LUT 3D
        lut_badge = 'OFF'
        lut_col = GRAY
        lut_detail = 'Nessuna LUT attiva (usa [13] per DJI D-Log M -> Rec.709)'
        if not has_ffmpeg or not has_lut3d:
            lut_badge = 'NO'
            lut_col = GRAY
            lut_detail = 'Filtro lut3d non disponibile in ffmpeg'
        elif cfg['LutEnabled']:
            lut_file = str(cfg.get('LutPath') or '').strip()
            if lut_file and os.path.isfile(lut_file):
                lut_badge = 'ATTIVA'
                lut_col = YELLOW
                lut_detail = f"{os.path.basename(lut_file)} ({cfg['LutInterp']})"
            else:
                lut_badge = 'MANCANTE'
                lut_col = RED
                lut_detail = f"{os.path.basename(lut_file)} (file non trovato!)" if lut_file else 'Nessun file selezionato (usa [13])'
        elif str(cfg.get('LutPath') or '').strip():
            lut_detail = f"Disattivata (salvata: {os.path.basename(cfg['LutPath'])})"
        write_box_badged_line('LUT', lut_badge, lut_col, lut_detail, detail_color=YELLOW if lut_badge == 'ATTIVA' else GRAY)

        # Status badge 4: Foto
        if not magick_exe:
            photo_badge = 'NO'
            photo_col = GRAY
            photo_detail = "ImageMagick non trovato (funzioni foto disattivate)"
        elif not magick_ssim:
            photo_badge = 'SENZA SSIM'
            photo_col = YELLOW
            et_str = ', exiftool' if exiftool_exe else ''
            photo_detail = f"ImageMagick (Q{cfg['PhotoQuality']}, SSIM non disp!{et_str})"
        else:
            photo_badge = 'OK'
            photo_col = GREEN
            et_str = ', exiftool' if exiftool_exe else ''
            photo_detail = f"ImageMagick (Q{cfg['PhotoQuality']}, SSIM {cfg['PhotoSsim']:.3f}{et_str})"
        write_box_badged_line('Foto', photo_badge, photo_col, photo_detail)

        # Status badge 5: Audio
        a_spec = get_audio_format_spec(cfg['AudioFormat'])
        audio_ok = test_audio_encoder_available(cfg['AudioFormat'])
        audio_badge = a_spec['Key'].upper() if audio_ok else 'NO'
        audio_col = GREEN if audio_ok else GRAY
        if not has_ffmpeg:
            audio_detail = "ffmpeg non trovato"
        elif not audio_ok:
            audio_detail = f"Encoder {a_spec['Codec']} non disponibile in ffmpeg"
        else:
            lay_lbl = 'Artista/Album' if cfg['AudioLayout'] == 'artist_album' else 'mirror'
            audio_detail = f"{a_spec['Label']} {cfg['OpusBitrate']} kb/s • {lay_lbl} • Cover {format_on_off(cfg['OpusCover'])}"
        write_box_badged_line('Audio', audio_badge, audio_col, audio_detail)

        # Status badge 6: YouTube
        yt_sec = resolve_yt_secrets(yt_uploader_exe)
        if not yt_uploader_exe:
            yt_badge = 'NO'
            yt_col = GRAY
            yt_detail = "youtubeuploader non trovato (opzionale: usa tools/youtube/)"
        elif not yt_sec:
            yt_badge = 'NO SECRETS'
            yt_col = YELLOW
            yt_detail = "client_secrets.json mancante (mettilo in tools/youtube/)"
        else:
            yt_badge = 'OK'
            yt_col = GREEN
            yt_v = f"v{yt_uploader_ver} " if yt_uploader_ver else ''
            yt_detail = f"youtubeuploader {yt_v}({cfg['YtPrivacy']}, sorgente {cfg['YtSourceMode']})"
        write_box_badged_line('YouTube', yt_badge, yt_col, yt_detail)

        write_box_sep()
        write_box_line("  CARTELLA E ANALISI", color=CYAN)
        write_box_line("   [1] Scegli cartella sorgente (trascina o premi Invio per sfogliare)")
        write_box_line("   [2] Analizza cartella (elenco video, foto e libreria audio)")
        write_box_line("   [14] Rinomina file in massa (prefisso/suffisso, data auto, undo)")

        write_box_line("  VIDEO (HEVC + VMAF + LUT)", color=CYAN)
        write_box_line("   [3] Comprimi VIDEO (solo compressione)")
        write_box_two_col("   [4] Comprimi VIDEO + verifica VMAF + retry auto", "*consigliato  ", right_color=GREEN)
        write_box_line("   [5] Solo verifica VIDEO (output gia' presenti)")
        write_box_line("   [11] Test qualita' su un VIDEO (confronto di piu' valori CQ/CRF)")
        write_box_line("   [12] Master colorato (applica LUT alta qualita', cartella colored)")
        write_box_line("   [13] Gestisci LUT 3D .cube (attiva/disattiva o scegli file)", color=YELLOW)
        write_box_line("   [15] Carica VIDEO su YouTube (youtubeuploader, log + resume)")

        write_box_line("  FOTO (JPEG + SSIM)", color=CYAN)
        write_box_line("   [7] Comprimi FOTO JPEG (+ verifica SSIM e metadati + retry)")
        write_box_line("   [8] Solo verifica FOTO (output gia' presenti)")
        write_box_line("   [9] Test qualita' su una FOTO (confronto di piu' valori Q)")

        write_box_line("  AUDIO (Opus focus • M4A / AAC / MP3 • aggregazione musNav)", color=CYAN)
        write_box_line("   [10] Converti / aggrega AUDIO (Opus/M4A/AAC/MP3, tag, cover, Artista/Album)")

        write_box_line("  SISTEMA", color=CYAN)
        write_box_two_col("   [6] Impostazioni", "[0] Salva ed esci  ", left_color=CYAN, right_color=GRAY)
        write_box_bottom()
        
        c = read_box_prompt("Scelta")
        if c == '1':
            select_folder()
        elif c == '2':
            show_scan()
        elif c == '3':
            start_batch('compress')
        elif c == '4':
            start_batch('full')
        elif c == '5':
            start_batch('verify')
        elif c == '11':
            show_video_test()
        elif c == '12':
            start_batch('master')
        elif c == '13':
            select_lut()
        elif c == '14':
            show_bulk_rename()
        elif c == '15':
            show_youtube_upload()
        elif c == '6':
            show_settings_menu()
        elif c == '7':
            start_batch('full', 'photo')
        elif c == '8':
            start_batch('verify', 'photo')
        elif c == '9':
            show_photo_test()
        elif c == '10':
            start_batch('compress', 'audio')
        elif c == '0':
            save_config()
            return

def main():
    import_config()
    print_color('Controllo ffmpeg / NVENC / QSV / VMAF / ImageMagick ...', GRAY)
    if not test_tools():
        wait_enter()
        sys.exit(1)
    show_main_menu()

if __name__ == '__main__':
    main()
