// For a screenshot: every common character typed on the page (tests/test_typed.py COMMON), in rows, at the large size,
// with sample lines; the visual check of the text tool's glyphs (a screenshot of the page, `./stevinctl shot`).
import { drag, key, waitFor } from './drive.js';

const ROWS = ['∀ ∃ ∄ ∈ ∉ ∋ ⊆ ⊂ ⊇ ⊃ ⊄ ⊈ ∪ ∩ ⋃ ⋂ ∖ ∅', 'ℕ ℤ ℚ ℝ ℂ 𝔹  ∧ ∨ ¬ ⊤ ⊥ ⊢  ∑ ∏ ∫ ∂ ∇ ∞ √',
  '→ ← ↔ ⇒ ⇐ ⇔ ↦ ↑ ↓ ⟶', '= < > ≤ ≥ ≰ ≱ ≠ ≈ ≡ ≃ ≅ ∼ ≪ ≫ ∣ ∤', '∘ • · × ÷ ± ⊓ ⊔ ⊕ ⊗ ‖ ⌊x⌋ ⌈x⌉ ⟨a, b⟩ ⟦a⟧ ℓ′ 90° ∎ …',
  'αβγδεζηθικλμνξοπρστυφχψω ϕϑϵ', 'ΓΔΘΛΞΠΣΦΨΩ ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ', 'x₀ x₁₂ aᵢ bⱼ cₖ yₙ x⁰ x¹ 2ⁿ x⁻¹ Aᵀ Sᶜ aᵇ',
  '∀ ε > 0, ∃ δ > 0, |x − a| < δ → |f x − f a| < ε', 'theorem t (n : ℕ) (h : 0 < n) : ∑ i ∈ Finset.range n, i ≤ n ^ 2',
  'A ⊆ B ∪ C ↔ ∀ x ∈ A, x ∈ B ∨ x ∈ C', 'costs $5 and $x^2 + y_1$ in TeX'];

export default async function (stevin) {
  try {
    await waitFor(() => stevin.link.state === 'open', 'the link');
    const type = (s) => document.execCommand('insertText', false, s);
    key('t', {}, document.body);
    document.querySelector('#text-sizes button[data-size="large"]').click();
    let y = 30;
    for (const s of ROWS) {
      await drag([[30, y], [30, y]]); type(s); key('Escape', {}, document.activeElement);
      await waitFor(() => !document.querySelector('textarea.textbox'), 'commit');
      y += 62;
    }
    key('p', {}, document.body);
    document.title = 'done';
  } catch (e) { document.title = `error: ${e.message}`; }
}
