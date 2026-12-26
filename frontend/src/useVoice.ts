// Speaking to Genie and hearing it answer, with the browser's own speech features. No audio passes through Twiggy.

import { useRef, useState } from "react";

// TypeScript doesn't ship types for speech recognition, so this describes the few parts used here.
type SpeechResult = { isFinal: boolean; 0: { transcript: string } };
type SpeechRecogniser = {
  lang: string;
  interimResults: boolean;
  onresult: (event: { results: ArrayLike<SpeechResult> }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start: () => void;
  stop: () => void;
};
type SpeechRecogniserClass = new () => SpeechRecogniser;

const browserWindow = window as unknown as Record<string, SpeechRecogniserClass | undefined>;
const BrowserSpeechRecogniser = browserWindow.SpeechRecognition ?? browserWindow.webkitSpeechRecognition;

export const VOICE_LANGUAGES = { "en-IN": "English or Hinglish", "hi-IN": "हिन्दी" };
export type VoiceLanguage = keyof typeof VOICE_LANGUAGES;

type VoiceSettings = {
  language: VoiceLanguage;
  onWordsSoFar: (words: string) => void;
  onFinishedSpeaking: (words: string) => void;
  onProblem: (problem: string) => void;
};

export function useVoice({ language, onWordsSoFar, onFinishedSpeaking, onProblem }: VoiceSettings) {
  const [isListening, setIsListening] = useState(false);
  const recogniser = useRef<SpeechRecogniser | null>(null);

  function startListening() {
    speechSynthesis.cancel(); // otherwise the microphone would hear Genie's own voice
    const newRecogniser = new BrowserSpeechRecogniser!();
    recogniser.current = newRecogniser;
    newRecogniser.lang = language;
    newRecogniser.interimResults = true;
    newRecogniser.onresult = ({ results }) => {
      const words = Array.from(results, (result) => result[0].transcript).join("");
      if (results[results.length - 1].isFinal) onFinishedSpeaking(words);
      else onWordsSoFar(words);
    };
    newRecogniser.onerror = ({ error }) =>
      onProblem(
        error === "not-allowed"
          ? "The microphone is blocked. Allow it in the browser's address bar, then try again."
          : "I could not hear that. Try again, or type it.",
      );
    newRecogniser.onend = () => setIsListening(false);
    newRecogniser.start();
    setIsListening(true);
  }

  return {
    canListen: Boolean(BrowserSpeechRecogniser),
    isListening,
    startListening,
    stopListening: () => recogniser.current?.stop(),
  };
}

export function speakAloud(text: string) {
  const speech = new SpeechSynthesisUtterance(text);
  const hasHindiLetters = /[\u0900-\u097F]/.test(text);
  speech.lang = hasHindiLetters ? "hi-IN" : "en-IN";
  speechSynthesis.cancel();
  speechSynthesis.speak(speech);
}
