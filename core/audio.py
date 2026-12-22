"""半周期提示音。

Windows 上用 winsound.PlaySound 异步播放随程序打包的 WAV：
加热是上升双音，制冷是下降双音。没有音频文件或播放失败时退回
Windows 消息提示音；非 Windows 环境返回 False，由界面调用 Tk bell。
"""
from __future__ import annotations

from core.runtime import resource_root

try:
    import winsound
except ImportError:  # 非 Windows 环境
    winsound = None

SOUND_FILES = {
    "heat": "heat_rising.wav",
    "cool": "cool_falling.wav",
}
PROMPT_SOUNDS = {"加热": "heat", "制冷": "cool"}


def sound_path(kind):
    """返回提示音 WAV 路径；未知类型返回 None。"""
    filename = SOUND_FILES.get(str(kind))
    if filename is None:
        return None
    return resource_root() / "assets" / "audio" / filename


def play_prompt(kind):
    """异步播放加热/制冷提示音。

    成功发起播放返回 True；无 winsound 时返回 False，由调用者决定
    是否使用 Tk bell。没有自定义 WAV 时使用 winsound.MessageBeep。
    """
    if winsound is None:
        return False
    path = sound_path(kind)
    if path is not None and path.is_file():
        flags = (winsound.SND_FILENAME | winsound.SND_ASYNC
                 | winsound.SND_NODEFAULT)
        try:
            winsound.PlaySound(str(path), flags)
            return True
        except Exception:
            pass
    try:
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        return True
    except Exception:
        return False


def stop_prompt():
    """停止正在播放的提示音（若系统支持）。"""
    if winsound is None:
        return
    try:
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass
