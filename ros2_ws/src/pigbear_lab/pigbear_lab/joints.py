from math import isfinite, pi

NAMES = [f"{kind}_{corner}_joint" for kind in ("suspension","wheel")
         for corner in ("fl","fr","rl","rr")]

class DisplayJoints:
    def __init__(self):
        self.heights = [0.0]*4
        self.angles = [0.0]*4
        self.previous = None

    def set_heights(self, values):
        if len(values)==4 and all(20<=v<=120 for v in values):
            self.heights = [(70.0-v)/1000 for v in values]

    def rotate(self, rpm, stamp):
        if len(rpm)!=4 or not all(isfinite(v) for v in rpm):
            self.previous = None
            return
        if self.previous is not None:
            dt=stamp-self.previous
            if 0<dt<=0.25:
                self.angles=[(a+v*pi*dt/30)%(2*pi) for a,v in zip(self.angles,rpm)]
        self.previous=stamp
