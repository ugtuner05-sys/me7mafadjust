mafadjust.py -- rescale an ME7 MLHFM curve for a different MAF housing.
 
A port of mafadjust.php. Same maths, same results; the differences are that
it writes a bytearray instead of rebuilding the file string on every sample,
reports what it did instead of dying silently, and refuses to write a file it
knows is wrong.
 
WHAT IT DOES
------------
MLHFM is the sensor's linearisation curve: 256 or 512 points mapping the MAF
signal to air mass in kg/h. Put the same sensor element in a larger housing
and it sees a smaller fraction of the total flow, so every point has to be
scaled by the AREA ratio -- (new/old)^2, not new/old.
 
    mafadjust.py tune.bin 73 83 --offset 0x10D72
 
That is a 73 mm element moved into an 83 mm housing: 29.2% more air for the
same reading.
 
MODES
-----
The scaling is not a flat multiply for every sensor, which is why there are
four paths:
 
  standard   VAG ME7 hot-film, 512 points, 0.1 kg/h per bit, 200 kg/h offset.
             Reverse-flow detection means the curve is not linear, so the
             POINT-TO-POINT RATIOS are preserved and rebuilt from the top
             down -- scaling each point independently would distort the
             curve's shape.
 
  m3.8       file < 512 KB. 256 points, 0.125 kg/h per bit. Linear sensor
             with no reverse-flow region, so the same ratio walk applies.
 
  hitachi    linear sensor. The curve is compared against a straight line,
             and each point's deviation from that line is preserved while the
             line itself is rescaled.
 
  pwmmaf     file > 1536 KB. Big-endian, descending curve, 0.1 kg/h per bit.
             The flat regions at each end are held and only the working
             section is scaled, then the tail is smoothed back down.
 
The mode is chosen from the file size unless you name one.
