UGTuner MAF Rescale
===================

Rescales an ME7 MLHFM curve for a different MAF housing.

    python maf_gui.py          window
    python mafadjust.py -h     command line

WHY IT IS NOT A FLAT MULTIPLY
-----------------------------
MLHFM maps the sensor signal to air mass in kg/h. Put the same sensor element
in a bigger housing and it sees a smaller fraction of the flow, so the curve
scales by AREA -- (new/old) squared. 73 mm to 83 mm is +29.2%, not +13.7%.

The curve also is not a straight line: near zero it bends where the sensor
detects reverse pulsation. Scaling every point by the same number would
flatten that. The tool keeps each point's ratio to its neighbour and rebuilds
the curve from the top down, so the shape survives and only the scale moves.

MODES
-----
  Standard ME7   512 points, 0.1 kg/h per bit, 200 kg/h offset
  M3.8           256 points, 0.125 kg/h per bit  (files under 512 KB)
  Hitachi        linear sensor -- deviation from a straight line is preserved
  PWM MAF        big-endian, descending  (files over 1536 KB)

Auto picks from the file size, which is right unless you have a Hitachi.

THE PLOT
--------
Both curves are drawn together. The number at the top only tells you the peak
moved; the plot tells you whether the SHAPE survived -- a curve that has been
flattened, clipped at the 16-bit ceiling, or had its reverse-flow region lost
is obvious on sight and invisible in a summary line.

CHECKSUMS
---------
Not corrected. Run the output through me7sum, or open it in the tuner and
export, before flashing.

NOTE ON THE ORIGINAL
--------------------
Ported from mafadjust.php, with one bug not carried across: the PHP guarded
its ratio loop with `if($mlhfm[$i-1] > 0)` while dividing by `$mlhfm[$i+1]`.
Because of that index mismatch every point in the reverse-flow region was set
to zero -- on a typical 512-point curve that is around 100 points of the
calibration silently discarded.
UGTuner MAF Rescale
===================

Rescales an ME7 MLHFM curve for a different MAF housing.

    python maf_gui.py          window
    python mafadjust.py -h     command line

WHY IT IS NOT A FLAT MULTIPLY
-----------------------------
MLHFM maps the sensor signal to air mass in kg/h. Put the same sensor element
in a bigger housing and it sees a smaller fraction of the flow, so the curve
scales by AREA -- (new/old) squared. 73 mm to 83 mm is +29.2%, not +13.7%.

The curve also is not a straight line: near zero it bends where the sensor
detects reverse pulsation. Scaling every point by the same number would
flatten that. The tool keeps each point's ratio to its neighbour and rebuilds
the curve from the top down, so the shape survives and only the scale moves.

MODES
-----
  Standard ME7   512 points, 0.1 kg/h per bit, 200 kg/h offset
  M3.8           256 points, 0.125 kg/h per bit  (files under 512 KB)
  Hitachi        linear sensor -- deviation from a straight line is preserved
  PWM MAF        big-endian, descending  (files over 1536 KB)

Auto picks from the file size, which is right unless you have a Hitachi.

THE PLOT
--------
Both curves are drawn together. The number at the top only tells you the peak
moved; the plot tells you whether the SHAPE survived -- a curve that has been
flattened, clipped at the 16-bit ceiling, or had its reverse-flow region lost
is obvious on sight and invisible in a summary line.

CHECKSUMS
---------
Not corrected. Run the output through me7sum, or open it in the tuner and
export, before flashing.

NOTE ON THE ORIGINAL
--------------------
Ported from mafadjust.php, with one bug not carried across: the PHP guarded
its ratio loop with `if($mlhfm[$i-1] > 0)` while dividing by `$mlhfm[$i+1]`.
Because of that index mismatch every point in the reverse-flow region was set
to zero -- on a typical 512-point curve that is around 100 points of the
calibration silently discarded.


