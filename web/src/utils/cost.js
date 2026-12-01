// Estimated cost of one check, from its token usage and the list prices in
// data/prices.json (copied from eval/prices.json by `python -m eval.export_web`).
// A model without an exact entry uses the longest matching family prefix, as
// eval/run.py does. The result is an estimate, never a bill: the interface
// always marks it "est.".
import PRICES from '../data/prices.json';

// { model, inputPerMtok, outputPerMtok, basis } or null when no price is known.
export function priceFor(model, prices = PRICES) {
  if (!model || !prices?.models) return null;
  const models = prices.models;
  const exact = models[model];
  const family = exact
    ? model
    : Object.keys(models)
        .filter((name) => model.startsWith(name))
        .sort((a, b) => b.length - a.length)[0];
  if (!family) return null;
  const entry = models[family];
  const asOf = entry.as_of ?? prices.as_of; // an entry may carry its own date
  const basis = exact
    ? `${family} list price (${asOf})`
    : `${family} list price (${asOf}); no exact entry for ${model}, so the nearest family price is used`;
  return { model: family, inputPerMtok: entry.input_per_mtok, outputPerMtok: entry.output_per_mtok, basis };
}

// { usd, basis } or null.
export function estimateCost(usage, model, prices = PRICES) {
  const price = priceFor(model, prices);
  if (!price || !usage) return null;
  const usd = ((usage.input_tokens ?? 0) * price.inputPerMtok + (usage.output_tokens ?? 0) * price.outputPerMtok) / 1e6;
  return { usd, basis: price.basis };
}

// "$0.0167": four decimals below one cent would round to $0.00.
export function formatUsd(usd) {
  if (usd == null) return '—';
  return usd < 1 ? `$${usd.toFixed(4)}` : `$${usd.toFixed(2)}`;
}
