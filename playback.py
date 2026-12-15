"""
Plays one stereo track through the sound card: a region of it, optionally looping back to a loop point.
"""

import sounddevice


class Engine:
    def __init__(self):
        self.samples = None   # float32 (sample, 2)
        self.sample_rate = 0
        self.position = 0     # next sample to play
        self.start = 0        # region that plays, [start, end)
        self.end = 0
        self.loop_to = None   # sample to continue from when the end is reached, None = stop there
        self.volume = 0.7
        self._output = None

    def load(self, samples, sample_rate):
        self.pause()
        self.samples = samples
        self.sample_rate = sample_rate
        self.position = self.start = 0
        self.end = len(samples)

    @property
    def playing(self):
        return self._output is not None and self._output.active

    def _fill(self, output, frames, time, status):
        filled = 0
        while filled < frames:
            if self.position >= self.end:
                if self.loop_to is None or self.loop_to >= self.end:
                    output[filled:] = 0
                    raise sounddevice.CallbackStop
                self.position = self.loop_to

            count = min(frames - filled, self.end - self.position)
            output[filled: filled + count] = self.samples[self.position: self.position + count] * self.volume
            self.position += count
            filled += count

    def play(self):
        if self.samples is None or self.playing:
            return

        self.pause()
        if not self.start <= self.position < self.end:
            self.position = self.start

        # "low" halves the delay between a click and what is heard (about 0.09 s instead of 0.18 s)
        self._output = sounddevice.OutputStream(samplerate=self.sample_rate, channels=2, dtype="float32", latency="low",
                                                callback=self._fill)
        self._output.start()

    def pause(self):
        if self._output is not None:
            self._output.close()
            self._output = None

    def seek(self, position):
        self.position = min(max(int(position), 0), max(len(self.samples) - 1, 0))
