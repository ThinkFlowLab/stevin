# Vendor logos

The marks of the model vendors, for the toolbar's model choosers (`client/logos.js`, 2026-11-05). Taken once on
2026-11-05 from the icons OpenRouter's own site shows for each vendor: `https://openrouter.ai/images/icons/<Name>`
for anthropic, openai, google (`GoogleGemini.svg`), microsoft, deepseek, qwen, mistralai (`Mistral.png`), meta-llama
(`Meta.png`), moonshotai and cohere. For x-ai, z-ai, minimax, nvidia, amazon and inclusionai the site shows the vendor's
own favicon through Google's favicon service, and these were taken from there. The PNGs were reduced to at most 96 px.
Each SVG was read before it was committed: shapes and gradients only, no script.

The marks are their vendors' trademarks. They are used here only to say which vendor a model is from. The page never
fetches a logo at runtime. A vendor without a file here is drawn as a circle with its initial.

To add a vendor: save its icon as `<OpenRouter id prefix>.svg` or `.png` here, and add the prefix to `LOGOS` in
`client/logos.js`.
