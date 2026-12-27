# Código fuente de los componentes GPL, LGPL y MPL

Localiza las versiones exactas que contiene esta compilación. **Es información, no una oferta de entrega de fuentes**, y por sí sola no cumple las obligaciones de quien distribuya copias.

## FFmpeg y sus bibliotecas

La rueda oficial de PyAV 18.1.1 usa la compilación [pyav-ffmpeg 8.1.3-1](https://github.com/PyAV-Org/pyav-ffmpeg/tree/8.1.3-1), con sus [scripts](https://github.com/PyAV-Org/pyav-ffmpeg/tree/8.1.3-1/scripts) y [parches](https://github.com/PyAV-Org/pyav-ffmpeg/tree/8.1.3-1/patches). Las huellas son las que fija esa receta.

| Componente | Código fuente | SHA-256 |
| --- | --- | --- |
| FFmpeg 8.1.3 | <https://ffmpeg.org/releases/ffmpeg-8.1.3.tar.xz> | `7138d28c96d9d3e3af4ee3d8cad72741f8ffb40da90c1112235dea3ecd3178a3` |
| x264 `b35605a` | <https://code.videolan.org/videolan/x264/-/archive/b35605ace3ddf7c1a5d67a2eb553f034aef41d55/x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.bz2> | `6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224` |
| x265 4.3 | <https://github.com/Multicorewareinc/x265/releases/download/4.3/x265_4.3.tar.gz> | `83c53e4c8bbb8f1e33ed59e10a7d621d1d7801ca853910c3eb41f038b8ffb121` |
| LAME (bwlame 4.1.0) | `https://github.com/basswood-io/bwlame/archive/refs/tags/v4.1.0.tar.gz`. **No disponible el 27-12-2026 (error 404).** | `f07647a8db7cf511cb6a82e69483bc3c1ad87355995a74193801029c368cb45c` |
| Opus 1.6.1 | <https://ftp.osuosl.org/pub/xiph/releases/opus/opus-1.6.1.tar.gz> | `6ffcb593207be92584df15b32466ed64bbec99109f007c82205f0194572411a1` |
| dav1d 1.5.4 | <https://code.videolan.org/videolan/dav1d/-/archive/1.5.4/dav1d-1.5.4.tar.bz2> | `2abfb0c89212e6e4733a54e0ae509ec00a5b845a6360946f918806e14aedb011` |
| SVT-AV1 4.3.0 | <https://gitlab.com/AOMediaCodec/SVT-AV1/-/archive/v4.3.0/SVT-AV1-v4.3.0.tar.bz2> | `9223ce06e6172ad41357ed23b3b00f036e03794b86b0e20ea9ccb3f648b8955d` |
| libvpx 1.17.0 | <https://github.com/webmproject/libvpx/archive/refs/tags/v1.17.0.tar.gz> | `1020f184046187baa2985dbde38e0691f49c44088bca7a1842b0236c6081dc0a` |
| libwebp 1.6.0 | <https://github.com/webmproject/libwebp/archive/refs/tags/v1.6.0.tar.gz> | `93a852c2b3efafee3723efd4636de855b46f9fe1efddd607e1f42f60fc8f2136` |
| libvmaf 3.2.1 | <https://github.com/Netflix/vmaf/archive/refs/tags/v3.2.1.tar.gz> | `5df7386911bc15fd1ca783132528748d219768ae4fc5f8e0b61184f041648092` |
| Intel VPL 2.17.0 | <https://github.com/intel/libvpl/archive/refs/tags/v2.17.0.tar.gz> | `4de3e2faf1e8307fb282e4a43f443191810f6a6b0a484fffa7995ba1c814c6ec` |

GNU libiconv 1.19 y las bibliotecas de GCC 16.2.0 proceden de MSYS2: <https://mirror.msys2.org/mingw/sources/>. La receta no fija su revisión exacta.

La configuración de FFmpeg está grabada en `avcodec-62-*.dll`. El parche que permitió incluir x264 y x265 sin declarar la compilación como GPL está en `FFmpeg/pyav-ffmpeg-8.1.3-1.patch.txt`.

## MPL-2.0

| Componente | Código fuente |
| --- | --- |
| option-ext 0.2.0 (hf-xet) | <https://static.crates.io/crates/option-ext/option-ext-0.2.0.crate> |
| colored 3.1.1 (hf-xet) | <https://static.crates.io/crates/colored/colored-3.1.1.crate> |
| tqdm 4.70.2 | <https://pypi.org/project/tqdm/4.70.2/#files> |
