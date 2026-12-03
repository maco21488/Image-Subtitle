// Inpaint ("clean") layers of a .mgt project: opaque only where the editor removed text or SFX.
// They are drawn between the page image and the masks/text, and hidden together with those in the original view.
const LAYER_CACHE_LIMIT = 6;
const layerImages = new Map(); // url -> decoded Image; insertion order doubles as age

// The layer a page uses: its project "clean_layer" entry looked up in the {entry: url} map the app extracted.
function layerUrlForPage(page, urlsByEntry) {
  return (page && page.cleanLayer && urlsByEntry && urlsByEntry[page.cleanLayer]) || '';
}

// Calls back with the decoded layer, or null when there is none or it fails to load, so the page still shows.
function loadLayerImage(url, callback, createImage = () => new Image()) {
  if (!url) { callback(null); return; }
  const cached = layerImages.get(url);
  if (cached) { callback(cached); return; }
  const image = createImage();
  image.onload = () => {
    layerImages.set(url, image);
    while (layerImages.size > LAYER_CACHE_LIMIT) layerImages.delete(layerImages.keys().next().value);
    callback(image);
  };
  image.onerror = () => callback(null);
  image.src = url;
}

function forgetLayerImages() { layerImages.clear(); }

// Stretched over the whole page, as the desktop reader does when the page has another size than the layer.
function drawLayer(ctx, image, width, height) {
  if (image) ctx.drawImage(image, 0, 0, width, height);
}

if (typeof module !== 'undefined') module.exports = { layerUrlForPage, loadLayerImage, forgetLayerImages, drawLayer };
