import sys
try:
 import numpy
 print('NUMPY_OK',numpy.__version__)
except Exception as e:
 print('NUMPY_BLOCKED',type(e).__name__,str(e)[:120])
