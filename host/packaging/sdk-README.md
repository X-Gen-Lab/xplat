# Standalone XPlat C SDK

From the extracted directory, run the codec, CRC, ring buffer, FSM, logging and framing contract tests, then link and run the example.

```sh
make -C sdk test
make -C sdk app OUT=/tmp/xplat-link-demo
/tmp/xplat-link-demo
make -C sdk install DESTDIR="$PWD/stage" PREFIX=/usr
cc platform/sdk/examples/host_demo.c -Istage/usr/include -Lstage/usr/lib -lxplat_link -o /tmp/xplat-installed-demo
/tmp/xplat-installed-demo
```

This source distribution targets C99 with eight-bit bytes for Link. Foundation headers and Link retain the APIs in `platform/sdk/include`. The unpacked `contracts` tree specifies callable behavior for additional providers. Each component declares its own capability and memory requirements. See `platform/sdk/README.md` and `platform/sdk/foundation.md` for wire behavior, caller-owned buffers and independently consumable headers. The release SPDX document records the provenance and digest of each included file.

XPlat has no declared license for its own SDK sources. The release SPDX record uses `NOASSERTION`. Obtain the applicable terms from the rights holder before incorporating or redistributing this SDK in a downstream product.
