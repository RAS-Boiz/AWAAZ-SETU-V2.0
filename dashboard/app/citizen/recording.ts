type TurnEnd = "silence" | "no-speech" | "time-limit" | null;

// Saaras REST accepts clips up to 30 seconds. Leave room for recorder and timer jitter.
const MAX_RECORDING_MS = 27_000;
const NO_SPEECH_TIMEOUT_MS = 10_000;
const ACTIVE_SPEECH_MARGIN_MS = 500;
const SPEECH_RMS = 0.035;

export function createTurnRecorderTiming(allowsLongAnswers: boolean) {
  const silenceMs = allowsLongAnswers ? 2600 : 1600;
  let lastSpeechMs: number | null = null;

  return {
    observe(elapsedMs: number, rms: number): TurnEnd {
      if (rms > SPEECH_RMS) lastSpeechMs = elapsedMs;
      if (lastSpeechMs === null) {
        return elapsedMs >= NO_SPEECH_TIMEOUT_MS ? "no-speech" : null;
      }
      const quietMs = elapsedMs - lastSpeechMs;
      if (elapsedMs >= MAX_RECORDING_MS) {
        return quietMs < ACTIVE_SPEECH_MARGIN_MS ? "time-limit" : "silence";
      }
      return quietMs >= silenceMs ? "silence" : null;
    },
  };
}
