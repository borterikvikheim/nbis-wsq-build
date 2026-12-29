# NBIS 5.0.0 source and rights

This repository contains build scripts for `cwsq` and `dwsq` from NIST Biometric Image Software (NBIS) 5.0.0. It does not distribute the NBIS source archive or compiled NBIS binaries.

[NIST describes NBIS as public domain and freely distributable](https://www.nist.gov/services-resources/software/nist-biometric-image-software-nbis). NIST's [software disclaimer](https://www.nist.gov/copyrights-disclaimers) asks distributors to keep its notice intact, acknowledge NIST as the software source, and identify modifications. Read the notices in the exact source archive before distributing NBIS source or binaries. The archive may contain third-party components with separate notices or conditions; their status has not been audited by this repository.

The [MIT license](LICENSE) applies to this repository's original scripts, workflow, Dockerfile, and documentation only. It does not license NBIS, generated binaries, or any third-party components. Building NBIS with these scripts does not change those rights or notices.

## Review status for future binary distribution

The original archive is not present in this repository, so its internal notices and the provenance of libraries linked into `cwsq` and `dwsq` have not been checked here. Before packaging binaries, inspect the exact verified archive for NIST notices, component-specific copyright and license files, and any third-party code used by these two tools. Preserve applicable notices, acknowledge NIST as the source, and document any modifications as requested by NIST's software disclaimer. Also review the runtime dependencies recorded in `DEPENDENCIES.txt` for each platform. Distribution approval remains open until that review is complete.
