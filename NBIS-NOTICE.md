# NBIS 5.0.0 source and rights review

This repository's MIT license covers its original scripts, workflow, Dockerfile, and documentation. It does not license NBIS source, compiled NBIS tools, or third-party components.

## Archive and reviewed sources

The original archive was found at `../nbis-build/source/nbis_v5_0_0.zip` on 2026-12-29. It was read without changing that project. Its SHA-256 was verified as `0adf8ab0f6b0e4208de50ca00ba21d3d77112ecd66288757ddfed21f6bee92c3` before inspection. The archive is not stored in this repository.

The `cwsq` and `dwsq` Makefiles in `Rel_5.0.0/imgtools/src/bin/` list the same seven static libraries: `libimage.a`, `libihead.a`, `libwsq.a`, `libjpegl.a`, `libfet.a`, `libioutil.a`, and `libutil.a`, plus the system math library. Their listed sources are under `imgtools/src/lib/` and `commonnbis/src/lib/`. A source-level scan found the same full NIST license and disclaimer header in 139 relevant C and header files. One `libwsq` source, `imgtools/src/lib/wsq/cropcoeff.c`, has a separate full MITRE-modified NIST notice. Its Makefile compiles it into `libwsq.a`; no references to its crop functions were found in the reviewed `cwsq`, `dwsq`, or library source files outside `cropcoeff.c`. Static archive membership alone does not prove that this object is included in the final executable.

The package templates preserve the complete archived headers in [NIST-NOTICE.txt](notices/NIST-NOTICE.txt) and [THIRD-PARTY-NOTICES.txt](notices/THIRD-PARTY-NOTICES.txt). The MITRE notice is included conservatively. Other third-party projects present elsewhere in the NBIS archive, such as OpenJPEG and libpng, are not listed as direct link inputs by these two tool Makefiles. This source-level review does not establish the complete object-level contents of each finished binary.

Two older, unstripped Linux executables found in the neighboring project's `dist/linux-x86_64/` were inspected read-only with `objdump`. They report `libm.so.6` and `libc.so.6` as dynamic dependencies and show no `cropcoeff` symbols. This supports, but does not prove for the four new CI builds, that the MITRE object is omitted by static linking. Those neighboring binaries are not release inputs; their build metadata was not available for this review.

There is a concrete question if the MITRE-authored `cropcoeff.c` object appears in a release binary: its archived notice calls the work public domain under 17 U.S.C. § 105 while identifying a MITRE author working under a government contract. [Section 101 defines a U.S. Government work by authorship of a government officer or employee in official duties](https://uscode.house.gov/us/usc/119-118/t17/s101/). The notice may reflect other rights granted to the government, but the archive does not establish that basis. Preserve the MITRE notice in every candidate and obtain a rights decision before distributing a binary that includes that object. The CI binary review now checks its symbols per platform; this check has not yet run on the new workflow revision.

[NIST describes NBIS as public domain and freely distributable](https://www.nist.gov/services-resources/software/nist-biometric-image-software-nbis). Its [current software disclaimer](https://www.nist.gov/copyrights-disclaimers) also calls for retention of the applicable notice, acknowledgment of NIST, and identification of modifications. The build kit changes generated `rules.mak` to add `-fcommon`; it does not change NIST C source. The generated `build-rules.diff` accompanies each candidate package.

## Items to verify before public binary distribution

- Review each CI `SYMBOL-REVIEW.txt` and the finished binaries or linker maps to confirm whether `cropcoeff.o` was selected. Resolve the MITRE rights question if it is present.
- Review each platform's `DEPENDENCIES.txt` and test the candidate on its intended runtime. System runtime libraries are referenced, not bundled, by the package script. If any runtime library is bundled later, its complete applicable license and notice must be added.
- Check the applicable NIST notice and distribution terms against the exact archive and the intended release package. Confirm any organizational legal or release approval required for binary publication.

This review prepares notices and identifies remaining checks. It is not an approval to publish binaries.
