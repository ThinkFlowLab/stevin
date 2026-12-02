// For a screenshot: the Chair's panel with a message waiting for its reply (no agents on the test server), the bubble moving.
import { waitFor, pause } from './drive.js';
export default async function (stevin) {
  await waitFor(() => stevin.link.state === 'open', 'the link');
  document.getElementById('chair-open').click();
  stevin.chairPanel.say('How do I fix this?', 'keyboard');
  await pause(3200);
  document.title = 'done';
}
