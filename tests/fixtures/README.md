# EOS Operations captures

These exchanges were captured from the [two-node lab](../lab/README.md) over eAPI. The directory uses the EOS version returned by the switch. Each file records the request format, commands after `enable`, and the corresponding JSON-RPC reply.

The test harness substitutes the request ID for replay. The startup-config capture has the disposable lab user's password hash redacted. The CPU capture omits the per-process table, which the environment operation does not use.
