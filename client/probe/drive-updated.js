// The notice "Stevin has been updated" (R-143, R-268): after an update to a release it names the release and links its
// notes, with the commits under it; between releases it says the version, as before.
import { run } from './drive.js';

export default async function () {
  const m = await import('../update.js');
  const gone = () => { const b = document.getElementById('update-note'); if (b) b.remove(); };
  await run([
    ['a_release_is_named_with_a_link_to_its_notes', () => {
      const box = m.show({ commit: 'abcdef1234567', seen: '0123456789ab', subjects: ['c3', 'c2'], more: 0,
        release: { tag: '2026.12-rc2', url: 'https://github.com/o/s/releases/tag/2026.12-rc2' } });
      const text = box.textContent;
      if (!text.startsWith('Stevin has been updated to 2026.12-rc2')) throw new Error(`title: ${text}`);
      const a = box.querySelector('a');
      if (!a || a.href !== 'https://github.com/o/s/releases/tag/2026.12-rc2' || a.target !== '_blank') throw new Error(`link: ${a && a.href}`);
      if (!/What changed \(2 changes\)/.test(text)) throw new Error(`the commits: ${text}`);
      if (/Now at version/.test(text)) throw new Error('the hash beside the release');
      gone();
    }],
    ['a_release_without_its_commits_shows_no_hash', () => {
      const box = m.show({ commit: 'abcdef1234567', seen: null, subjects: [], more: 0, release: { tag: '2026.12-rc2', url: '' } });
      if (box.textContent.includes('abcdef1') || box.querySelector('a')) throw new Error(`said: ${box.textContent}`);
      gone();
    }],
    ['between_releases_the_version_as_before', () => {
      const box = m.show({ commit: 'abcdef1234567', seen: '0123456789ab', subjects: [], more: 0, release: null });
      if (!box.textContent.startsWith('Stevin has been updated') || !box.textContent.includes('Now at version abcdef1.')) throw new Error(`said: ${box.textContent}`);
      gone();
    }],
  ]);
}
