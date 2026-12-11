// A model service without the speech model (doc/spec/2-page/voice.md): setup wrote `[speech] unavailable` with why, and
// the talk button is greyed with that reason as its hover text, whatever the consent to speech says.
import { waitFor, run } from './drive.js';

export default async function (stevin) {
  const talk = document.getElementById('talk');
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['talk_is_greyed_and_says_the_speech_model_is_unavailable', async () => {
      await waitFor(() => talk.disabled, 'talk greyed');
      if (!/^Speech is off: the speech model is unavailable at anthropic \(it has no speech recognition\)$/.test(talk.title)) {
        throw new Error(`talk says: ${talk.title}`);
      }
    }],
  ]);
}
