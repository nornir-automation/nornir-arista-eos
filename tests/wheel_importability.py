"""Check that an installed wheel registers the plugin. CI and the release workflow run this script, not pytest."""

from importlib.metadata import entry_points, version

from nornir_arista_eos import CONNECTION_NAME, EosConnection

[entry_point] = entry_points(group="nornir.plugins.capability_connections", name=CONNECTION_NAME)
if entry_point.load() is not EosConnection:
    raise SystemExit(f"Entry point {CONNECTION_NAME} does not load EosConnection")
print(f"nornir-arista-eos {version('nornir-arista-eos')} registers the {CONNECTION_NAME} connection")
