# Two-node cEOS Operations lab

The topology uses the Containerlab image tag `registry.opsmill.io/external/ceos-image:4.29.0.2F`. The image used for verification reported `4.28.9M-33818481.4289M` from `show version`. Set `image` in the topology to a locally loaded equivalent tag if needed.

Deploy on the Docker host with Containerlab. The nodes use disposable credentials and serve eAPI over HTTP on the lab bridge. The tests stage changes, save startup configuration, and roll back, so use disposable switches.

```bash
sudo containerlab deploy -t tests/lab/topology.clab.yml
EOS_LAB_PASSWORD=admin uv run --locked --extra operations pytest -m eos_lab
sudo containerlab destroy -t tests/lab/topology.clab.yml --cleanup
```

The test defaults to `172.30.39.11` and `172.30.39.12`. Override the management addresses with `EOS_LAB_EOS1` and `EOS_LAB_EOS2`, the username with `EOS_LAB_USERNAME`, or the eAPI transport with `EOS_LAB_TRANSPORT`. Keep the Ethernet1 addresses at `192.0.2.1/30` and `192.0.2.2/30`, with LLDP and BGP active on the link.
