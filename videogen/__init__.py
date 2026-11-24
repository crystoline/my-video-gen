"""MyVideoGen's pipeline code, one module per concern: config (settings), common (helpers), costs (what each
video has cost), claude, channels, writer (the script), voice, visuals, render and youtube.

pipeline.py runs it from the command line and webui.py from the browser. Inside the package a module
reaches another's names as module.name (config.MUSIC_PATH, common.log), never by importing the name, so a
value changed in its own module, by configure() or by a test, is what every caller sees.
"""
