"""Botning bo'limlari. Har biri o'z tool, buyruq va avtomatik xabarlarini e'lon qiladi; nomi va
izohi services/features.py da. Yangi bo'lim: shu yerga fayl qo'shib, ALL ro'yxatiga yozish kifoya."""

from modules import core, equipment, files, finance, tasks, templates

ALL = (core.MODULE, finance.MODULE, tasks.MODULE, equipment.MODULE, files.MODULE, templates.MODULE)
TOOLS = tuple(tool for module in ALL for tool in module.marked())
COMMANDS = {name: module.key for module in ALL for name in module.commands}
JOBS = {kind: module.key for module in ALL for kind in module.jobs}
