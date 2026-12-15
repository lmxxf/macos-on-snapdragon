#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Run from the pinned, patched edk2-gunyah checkout. Do not fetch unrelated
# OpenSSL test corpora or unit-test submodules recursively.
set -eu
git submodule update --init --depth 1 edk2
git -C edk2 submodule update --init --depth 1 --jobs 4 \
  BaseTools/Source/C/BrotliCompress/brotli \
  CryptoPkg/Library/MbedTlsLib/mbedtls \
  CryptoPkg/Library/OpensslLib/openssl \
  MdeModulePkg/Library/BrotliCustomDecompressLib/brotli \
  MdeModulePkg/Universal/RegularExpressionDxe/oniguruma \
  MdePkg/Library/MipiSysTLib/mipisyst \
  RedfishPkg/Library/JsonLib/jansson \
  SecurityPkg/DeviceSecurity/SpdmLib/libspdm \
  MdePkg/Library/BaseFdtLib/libfdt
sed '/^git submodule update --init --recursive --depth 1$/d' build.sh > build-local.sh
bash build-local.sh -D VIRTIO_GPU_ENABLE=FALSE -n 6
test -s edk2-gunyah.fd
