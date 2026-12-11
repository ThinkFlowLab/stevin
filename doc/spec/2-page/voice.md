---
title: Voice
order: 70
---
# Voice

Speech is for what a tap cannot express: an open-ended question about the page, a request in the mathematician's own
words. Voice speaks to the Chair (`5-agents/chair.md`), and only to the Chair; the Chair reads what was said as part
of the page's conversation. Every verb and every question with a fixed set of answers is a button, so a whole session
can run without a word, which matters in a shared office.

## Design

A tap on a talk button records until the next tap, and the page shows the recording where no hand can cover it
(R-15, R-17). The recording is kept beside the page's log and transcribed where the mathematician's consent to the component
speech allows (R-17; `7-platform/consent.md`, R-107), and the Chair is given the transcript as it came back. The
workspace never speaks: every reply is on the page (R-16).

## How it works

The browser makes the audio itself (16 kHz, mono). The workspace server receives the recording, stores it beside the
page's log and sends it to the configured speech endpoint, an OpenAI-compatible transcription service
(`6-runtime/models.md`, R-27). The transcript becomes a say of the mathematician in the Chair's thread (R-102),
marked as spoken.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Server → speech endpoint | The recording. The page's row names and words, as a vocabulary hint. | Everything else of the page. |

What the Chair is told with a spoken message is in `5-agents/chair.md`.

## Requirements

### R-15 · The microphone is open only during a recording the mathematician started

Voice input MUST be started by the mathematician: by a tap on a talk button, which records until the next tap, or by
holding a talk button (a press held longer than 0.6 s sends on release; a shorter press is a tap that starts the recording, and the
next tap sends it) or the pen's barrel button, on the paper,
which records until release. There are two talk buttons: one in the toolbar and a larger one, for the thumb, in the
Chair's panel. A tap before the microphone has opened is remembered, and the recording starts when it opens; a
release before it has opened records nothing. The microphone MUST NOT be open otherwise: only during a recording that
the mathematician started and that the page shows.

### R-16 · Replies are on the page only

In study mode, the only mode built, the system MUST reply only through elements on the page (rows, marks, the
Chair's thread, tap choices) and MUST NOT speak. A result that arrives while the mathematician works (a
counterexample, a literature hit, an answer) is shown and kept in the margin, so nothing is lost by working with the
sound off. Speech by the system belongs to discussion mode, which is not built; if it is built, it MUST end after a
settable period without spoken input, and every spoken sentence MUST also be written in the margin.

### R-17 · Where speech is transcribed; recordings kept; HTTPS for the tablet

Speech is recorded and transcribed under these rules:

- **Where it is transcribed.** Speech MUST be transcribed on a machine the mathematician controls, or, while the
  mathematician consents to speech (R-107), MAY be transcribed outside, at the `[speech]` endpoint (gpt-transcribe by
  default), reached through the metering proxy and metered like the models.
- **Without consent.** Speech is transcribed at a speech endpoint on a machine the mathematician controls if one is
  configured; if none is, the talk buttons MUST be off and MUST say why.
- **A model service without the speech model.** Setup and `./stevinctl models` MUST check, with a second of silence
  sent to the model service's transcription endpoint and never a recording, whether the service transcribes and under
  which spelling of the `[speech]` model (`openai/gpt-transcribe` at OpenRouter, `gpt-transcribe` at OpenAI's own API),
  and write that spelling. A service that offers none (Anthropic's offers no speech recognition) MUST be said at
  setup to leave voice unavailable; the talk buttons MUST then be off, saying that the speech model is unavailable at
  that service, unless a speech endpoint on a machine the mathematician controls takes the recordings.
- **The recordings.** They MUST stay where the workspace runs, beside the page's log.
- **No browser speech.** The browser's own speech service MUST NOT be used.
- **HTTPS.** A tablet MUST reach the workspace over HTTPS, with a local certificate authority whose root the tablet
  installs once (`./stevinctl tablet`), since its browser lends the microphone only to a secure page.
- **While a recording runs** (R-15) the page MUST show so where no hand on the button covers it, with a way to throw
  the recording away: a red frame pulses round the whole screen, a red bar at the top says "Recording for the Chair"
  with the seconds, Send and Cancel, and both talk buttons turn red and pulse; Cancel, or Escape, throws the recording
  away.
- **Silence.** Silence sends nothing, and the page says "nothing was heard": for a hold shorter than 0.35 s, for a
  recording whose loudest 50 ms stay below 0.01 RMS, and for a transcript that comes back empty.
- **The Chair's framing.** The Chair MUST be given the transcript as it came back, marked as spoken and told what a
  transcript is (words misheard or replaced by one that sounds alike, mathematics in words, filler and fragments),
  and the thread MUST show it marked as spoken. Nothing rewrites or condenses the transcript on the way (R-30).

### R-30 · A condensed transcript (withdrawn)

Required that the agents never receive a raw transcript: a condensed version was to be produced first, shown beside the
verbatim one, and correctable before the reply. Withdrawn: the Chair is given the transcript itself, marked
as spoken and told what a transcript is (R-17).

## Not built

- **Discussion mode** (R-16): a mode, opened by speaking, in which the agents may also answer in speech and reply to a
  question without waiting for a tap, ending after a settable number of seconds without spoken input. Study mode is the
  only mode.
- **Spoken replies** (text to speech) and captions of them in the margin.
- **Voice to agents other than the Chair.** Notes in ink (`2-page/rows-and-margin.md`, R-78) are the other prose
  channel to the agents; voice does not feed them.
