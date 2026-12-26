import sys

import cv2

from follow360.server import serve

if __name__ == "__main__":
    cv2.setNumThreads(4)
    serve(*sys.argv[1:])
