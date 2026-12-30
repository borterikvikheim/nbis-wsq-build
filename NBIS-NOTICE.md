# NBIS 5.0.0 source and rights review

This repository's MIT license covers its original scripts, workflow, Dockerfile, and documentation. It does not license NBIS source, compiled NBIS tools, or third-party components.

## Archive and reviewed sources

The original archive was found at `../nbis-build/source/nbis_v5_0_0.zip` on 2026-12-29. It was read without changing that project. Its SHA-256 was verified as `0adf8ab0f6b0e4208de50ca00ba21d3d77112ecd66288757ddfed21f6bee92c3` before inspection. The archive is not stored in this repository.

The `cwsq` and `dwsq` Makefiles in `Rel_5.0.0/imgtools/src/bin/` list the same seven static libraries: `libimage.a`, `libihead.a`, `libwsq.a`, `libjpegl.a`, `libfet.a`, `libioutil.a`, and `libutil.a`, plus the system math library. Their listed sources are under `imgtools/src/lib/` and `commonnbis/src/lib/`. A source-level scan found the same full NIST license and disclaimer header in 139 relevant C and header files. One `libwsq` source, `imgtools/src/lib/wsq/cropcoeff.c`, has a separate full MITRE-modified NIST notice. Its Makefile compiles it into `libwsq.a`; no references to its crop functions were found in the reviewed `cwsq`, `dwsq`, or library source files outside `cropcoeff.c`. Static archive membership alone does not prove that this object is included in the final executable.

The package templates preserve the complete archived headers in [NIST-NOTICE.txt](notices/NIST-NOTICE.txt) and [THIRD-PARTY-NOTICES.txt](notices/THIRD-PARTY-NOTICES.txt). The MITRE notice is included conservatively. Other third-party projects present elsewhere in the NBIS archive, such as OpenJPEG and libpng, are not listed as direct link inputs by these two tool Makefiles. This source-level review does not establish the complete object-level contents of each finished binary.

## CI binary review and its limits

GitHub Actions run `52622284424`, attempt `1`, at commit `b19bf033617a5d7bafa60faef4b193794c18e79c` passed builds, binary inspection, and package validation for Linux x86-64, macOS arm64, macOS x86-64, and Windows x86-64. It used NBIS `5.0.0` and build kit `0.1.0`. The eight `cwsq` and `dwsq` executables reported no MITRE `cropcoeff` symbols. Runtime import inspection found only target OS libraries, and the packages contain no bundled external runtime libraries. The Windows job also passed the ordinary PowerShell roundtrip. These results apply to that commit and run; artifact upload was disabled, so those exact packages are not available for release collection.

The inspection checks static symbol tables and runtime import tables. Absence of the named MITRE symbols is evidence that the `cropcoeff` functions were not linked as named symbols, but it is not a complete object-level proof about every byte of the executables. The source notice's authorship basis remains a conditional rights question if MITRE-authored code is present. Runtime imports identify referenced system libraries, not the compatibility of every target OS version. The package step verifies archive contents, notices, binary formats, checksums, and reports, but a downloaded four-platform release set still needs its combined validation and maintainer review.

Two older, unstripped Linux executables found in the neighboring project's `dist/linux-x86_64/` were inspected read-only with `objdump`. They report `libm.so.6` and `libc.so.6` as dynamic dependencies and show no `cropcoeff` symbols. Those neighboring binaries are not release inputs; their build metadata was not available for this review.

There is a conditional question if the MITRE-authored `cropcoeff.c` object appears in a release binary: its archived notice calls the work public domain under 17 U.S.C. § 105 while identifying a MITRE author working under a government contract. [Section 101 defines a U.S. Government work by authorship of a government officer or employee in official duties](https://uscode.house.gov/us/usc/119-118/t17/s101/). The notice may reflect other rights granted to the government, but the archive does not establish that basis. Preserve the MITRE notice in every candidate and obtain a rights decision before distributing a binary if that object is present. The four-platform CI symbol review did not find its named symbols; the maintainer must decide whether this evidence and the retained notice suffice for the intended distribution.

[NIST describes NBIS as public domain and freely distributable](https://www.nist.gov/services-resources/software/nist-biometric-image-software-nbis). Its [software distribution notice](https://www.nist.gov/open/license) calls for retention of the applicable notice, acknowledgment of NIST, and identification of modifications, as well as notices for bundled third-party software. The build kit changes generated `rules.mak` to add `-fcommon`; it does not change NIST C source. The generated `build-rules.diff` accompanies each candidate package.

## Remaining release checks

- Review the four CI `SYMBOL-REVIEW.txt` reports from the intended release commit and decide whether further object-level inspection or linker maps are needed to resolve the conditional MITRE question.
- Validate the four downloaded candidate archives together and test on the oldest intended Linux, macOS, and Windows runtimes. System runtime libraries are referenced, not bundled; if any library is bundled later, its applicable license and notice must be added.
- Confirm the archived NIST notice, the intended package contents, and maintainer rights approval before enabling artifact upload or publishing a release.

The successful CI run provides binary evidence for all four platforms. This review records its limits and is not an approval to publish binaries.
