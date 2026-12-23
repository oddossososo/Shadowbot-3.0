#!/usr/bin/env python3
"""Export a trained SBNNUE3 NPZ checkpoint to the exact C++ SNN3 binary format."""
from __future__ import annotations
import argparse, os, struct, tempfile
from pathlib import Path
import numpy as np

MAGIC=0x334E4E53
VERSION=1
INPUTS=768
ACC=1536
BUCKETS=8
QA=255
QB=64
SCALE=400
FEATURES=INPUTS*32
OUTPUTS=1536
EXPECTED_SIZE=28 + ACC*2 + FEATURES*ACC*2 + BUCKETS*OUTPUTS + 4


def export(source: str, destination: str) -> int:
    with np.load(source, allow_pickle=False) as data:
        fb=np.asarray(data["feature_bias"],dtype=np.float32)
        fw=np.asarray(data["feature_weights"],dtype=np.float32)
        ow=np.asarray(data["output_weights"],dtype=np.float32)
        bias=float(np.asarray(data["output_bias"]).item())
    if fb.shape!=(ACC,) or fw.shape!=(FEATURES,ACC) or ow.shape!=(BUCKETS,OUTPUTS):
        raise ValueError(f"shape mismatch: feature_bias={fb.shape}, feature_weights={fw.shape}, output_weights={ow.shape}")
    if not all(np.isfinite(x).all() for x in (fb,fw,ow)) or not np.isfinite(bias):
        raise ValueError("checkpoint contains NaN or infinite values")
    qfb=np.clip(np.rint(fb),-32768,32767).astype("<i2")
    qfw=np.clip(np.rint(fw),-32768,32767).astype("<i2")
    qow=np.clip(np.rint(ow),-128,127).astype("i1")
    qbias=int(np.clip(np.rint(bias*SCALE),-2147483648,2147483647))
    header=struct.pack("<IIIIIhhi",MAGIC,VERSION,INPUTS,ACC,BUCKETS,QA,QB,SCALE)
    out=Path(destination); out.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=out.name+".",suffix=".tmp",dir=out.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(header)
            stream.write(qfb.tobytes(order="C"))
            stream.write(qfw.tobytes(order="C"))
            stream.write(qow.tobytes(order="C"))
            stream.write(struct.pack("<i",qbias))
            stream.flush(); os.fsync(stream.fileno())
        size=os.path.getsize(tmp)
        if size!=EXPECTED_SIZE:
            raise RuntimeError(f"SNN3 size mismatch: {size} != {EXPECTED_SIZE}")
        os.replace(tmp,out)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print(f"Exported SBNNUE3: {out} ({EXPECTED_SIZE:,} bytes)")
    print(f"Quantization: feature int16, output int8, QA={QA}, QB={QB}, scale={SCALE}")
    return EXPECTED_SIZE


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input",required=True,help="NPZ written by train_nnue3.py")
    ap.add_argument("--output",default="training/artifacts/shadowbot-sbnnue3.candidate.nnue")
    args=ap.parse_args(); export(args.input,args.output)

if __name__=="__main__": main()
