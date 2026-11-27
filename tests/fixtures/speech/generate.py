"""Genera WAV ficticios con eSpeak NG local. Escribe solo en el destino de QA."""

import argparse
import ctypes as ct
import json
from math import gcd
from pathlib import Path
import wave

import numpy as np
from scipy.signal import resample_poly

RATE = 16000


def synthesize(library, entries):
    callback_type = ct.CFUNCTYPE(ct.c_int, ct.POINTER(ct.c_short), ct.c_int, ct.c_void_p)
    chunks = []

    @callback_type
    def receive(samples, count, _events):
        if samples and count:
            chunks.append(ct.string_at(samples, count * 2))
        return 0

    library.espeak_SetSynthCallback.argtypes = [callback_type]
    library.espeak_SetVoiceByName.argtypes = [ct.c_char_p]
    library.espeak_Synth.argtypes = [
        ct.c_char_p, ct.c_size_t, ct.c_uint, ct.c_int, ct.c_uint, ct.c_uint,
        ct.c_void_p, ct.c_void_p,
    ]
    library.espeak_SetSynthCallback(receive)
    assert library.espeak_SetVoiceByName(b"es") == 0
    assert library.espeak_SetParameter(1, 145, 0) == 0
    for row in entries:
        chunks.clear()
        phrase = row["reference"].encode("utf-8")
        assert library.espeak_Synth(phrase, len(phrase) + 1, 0, 1, 0, 1, None, None) == 0
        assert library.espeak_Synchronize() == 0
        assert chunks
        yield row, np.frombuffer(b"".join(chunks), dtype=np.int16).astype(np.float64)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--data-parent", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    library = ct.CDLL(str(args.library.resolve()))
    library.espeak_Initialize.argtypes = [ct.c_int, ct.c_int, ct.c_char_p, ct.c_int]
    source_rate = library.espeak_Initialize(2, 0, str(args.data_parent.resolve()).encode(), 0)
    if source_rate <= 0:
        raise SystemExit("No se pudo inicializar eSpeak NG")
    library.espeak_Info.argtypes = [ct.c_void_p]
    library.espeak_Info.restype = ct.c_char_p
    print(library.espeak_Info(None).decode(), source_rate)
    entries = json.loads(Path(__file__).with_name("corpus.json").read_text(encoding="utf-8"))
    args.output.mkdir(parents=True, exist_ok=True)
    factor = gcd(source_rate, RATE)
    try:
        for row, samples in synthesize(library, entries):
            samples = resample_poly(samples, RATE // factor, source_rate // factor)
            samples *= min(1, 16000 / np.max(np.abs(samples)))
            if "snr_db" in row:
                noise = np.random.default_rng(537).standard_normal(len(samples))
                scale = np.linalg.norm(samples) / (np.linalg.norm(noise) * 10 ** (row["snr_db"] / 20))
                samples += scale * noise
            pcm = np.clip(np.rint(samples), -32768, 32767).astype("<i2").tobytes()
            with wave.open(str(args.output / f"{row['id']}.wav"), "wb") as target:
                target.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                target.writeframes(pcm)
    finally:
        library.espeak_Terminate()


if __name__ == "__main__":
    main()
