# CLX-6260 Fast for macOS

A local print queue for a networked Samsung CLX-6260 Series printer. It accepts PDF jobs, preserves collated copies, and can start sending a complex color document while the Mac renders later pages.

This is an independent project. It has been tested with one CLX-6260 Series device. Hardware options, firmware and macOS printing support vary. The first release is a source distribution.

## Quick start

Use an ordinary signed-in macOS account on a trusted network. Run these commands from the extracted release directory. Replace the example address with the printer's own IPP URI. The check reads device attributes and submits no print job.

```sh
/usr/bin/python3 -B install.py check ipp://printer.example:631/ipp/printer
/usr/bin/python3 -B install.py install ipp://printer.example:631/ipp/printer
```

Select **CLX-6260 Fast** in the print dialog. A4, Tray 1, color and long-edge duplex are the initial settings. For reused paper, select one-sided printing and the MP Tray. Confirm the paper orientation at the printer. The installer creates a separate queue and does not change the default printer.

To print a PDF with a specific tray from Terminal, substitute your file name.

```sh
lp -d CLX6260_Fast -n 1 -o PageSize=A4 -o InputSlot=MultiPurpose \
   -o media-source=multi-purpose -o Duplex=None -o sides=one-sided \
   -o ColorModel=RGB -o print-color-mode=color report.pdf
```

## Requirements and optional acceleration

- macOS with a working `/usr/bin/python3` (Python 3.9 or later), CUPS PPD support, `ippeveprinter`, `cupsfilter`, `ipptool`, `cupstestppd` and permission to add printers. The queue uses a per-user LaunchAgent. Keep the installing account logged in.
- The printer must report the Samsung CLX-6260 Series model, a stable UUID, IPP and PostScript support. Installation records its own UUID locally. The bridge checks that identity before sending a job.
- The baseline PostScript path requires no Python packages. Optional optimizations use Poppler's `pdfinfo`, `pdffonts` and `pdftops` in `/opt/homebrew/bin`. The shared-font path depends on the generated PostScript layout. An unfamiliar layout selects the original macOS conversion.
- Optional QPDL acceleration requires the matching Samsung macOS driver already installed, including the executable `/Library/Printers/Samsung/UPD/Filters/rastertosec`. Supply your own original printer description file. The installer checks its uncompressed SHA-256 against the tested revision. No Samsung software or vendor PPD is distributed here.

To enable QPDL on a fresh installation, use the following commands in place of the quick start. A gzip-compressed PPD is also accepted. If the PPD revision is unfamiliar, omit the option.

```sh
/usr/bin/python3 -B install.py check ipp://printer.example:631/ipp/printer \
  --samsung-ppd /path/to/your/CLX-6260.ppd
/usr/bin/python3 -B install.py install ipp://printer.example:631/ipp/printer \
  --samsung-ppd /path/to/your/CLX-6260.ppd
```

## How jobs are handled

| Job | Conversion |
| --- | --- |
| Several collated copies | One prepared PostScript set replayed on the printer when it fits the tested limits. Larger sets stream in order. Odd duplex sets end with a blank back. |
| Large, single-copy, one-sided A4 color job | On eligible jobs the Mac renders at 600 dpi with the optional Samsung filter. The bridge checks page framing and tray selection and streams complete pages over IPP. |
| Eligible PostScript job | Poppler shares embedded fonts and defers independent font definitions until their first page. A transparent cover can retain the macOS rendering. |
| Other jobs | macOS PostScript conversion with the selected media and binding. |

The QPDL selector requires 3–100 portrait A4 pages with embedded fonts, a native PostScript size of 4–96 MB and at least 650 kB per page on average. It validates printer support before sending. It excludes grayscale, duplex and multiple copies. If conversion fails before submission, the bridge can use PostScript. After submission begins, check the physical pages before retrying any failed job. An interrupted transfer can leave a partial printout.

## Timing on one printer

The development queue printed the same six mixed text and graphics pages in A4 color on one side from the multipurpose tray. Each row is one run. First-sheet timing uses the printer's page counter. Completion uses the reported job state. The earlier queue recorded whole seconds.

| Path | First counter change | Job complete | Print payload |
| --- | ---: | ---: | ---: |
| Shared-font PostScript | 27.9 s | about 53 s | 10.36 MB |
| Streamed QPDL | 12.3 s | about 38 s | 5.79 MB |

The main improvement came before the first page. Later sheets averaged about 4.3 seconds apart on both paths. These observations do not predict timing on other trays or printers. The test checked job state, sheet counts and tray counters. Color accuracy and physical print quality were not independently measured.

## Operations

The local queue is `CLX6260_Fast`. The agent uses localhost port 49628 with discovery disabled. Its files and most recent job status are in `~/.local/lib/clx6260-fast`. The queue is intended for one trusted user on the Mac. Local processes may be able to submit work to the loopback service. Use trusted documents. Plain IPP is unencrypted.

```sh
lpstat -p CLX6260_Fast
cat ~/.local/lib/clx6260-fast/last-job.json
/usr/bin/python3 -B install.py remove
```

Wait for the queue to empty before removal. To change the printer or enable QPDL later, remove the existing installation first and run the install command again. Removal checks the launch agent and queue destination. It retains unexpected files for manual review.

## Offline tests

The tests use synthetic documents, ReportLab and Ghostscript (`gs` on PATH). Install the development requirements in a Python environment on macOS. Poppler enables the optional shared-font rendering test. The unit tests send no print jobs.

```sh
python3 -m pip install -r requirements-dev.txt
PYTHONPATH=driver python3 -B -m unittest discover -s tests -v
```
