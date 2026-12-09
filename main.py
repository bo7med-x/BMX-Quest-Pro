"""BMX Quest Pro - entry point.

Layout:
  core/    backend (config, database, proxies, quests)
  ui/      PySide6 interface: theme / widgets / loader / effects / pages / window
  assets/  theme.qss, fonts, images, sounds
"""
from ui.window import run

if __name__ == "__main__":
    run()
