"""Transport layer: mitmproxy addon, flow adapter and session routing.

These modules import nothing from mitmproxy: they work against duck-typed
flow objects (``flow.request``/``flow.response`` mitmproxy messages), so the
engine stays installable and testable without the proxy dependency.
"""
