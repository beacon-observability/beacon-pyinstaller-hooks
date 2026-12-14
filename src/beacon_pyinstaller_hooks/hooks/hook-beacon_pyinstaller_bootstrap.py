"""Opt-in hook complementing the community OTel package hook."""

from beacon_pyinstaller_hooks.collect import collect_support

datas, hiddenimports, selected_distributions = collect_support()
