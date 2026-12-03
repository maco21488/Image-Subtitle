const test = require('node:test');
const assert = require('node:assert/strict');
const { layerUrlForPage, loadLayerImage, forgetLayerImages, drawLayer } = require('../../main/assets/layer-render.js');

// Stand-in for `new Image()`: loads (or fails) as soon as `src` is set.
function fakeImages(failFor = []) {
  const created = [];
  const create = () => {
    const image = { onload: null, onerror: null };
    Object.defineProperty(image, 'src', {
      set(url) { image.url = url; created.push(url); queueMicrotask(() => (failFor.includes(url) ? image.onerror() : image.onload())); },
    });
    return image;
  };
  return { create, created };
}
const load = (url, create) => new Promise((resolve) => loadLayerImage(url, resolve, create));

test.beforeEach(() => forgetLayerImages());

test('a page finds its layer by the clean_layer entry of the project', () => {
  const urls = { 'inpaint/p1.png.webp': 'content://layer/1' };
  assert.equal(layerUrlForPage({ cleanLayer: 'inpaint/p1.png.webp' }, urls), 'content://layer/1');
  assert.equal(layerUrlForPage({ cleanLayer: 'inpaint/other.webp' }, urls), '');
  assert.equal(layerUrlForPage({ cleanLayer: '' }, urls), '');
  assert.equal(layerUrlForPage({ cleanLayer: 'inpaint/p1.png.webp' }, {}), '');
  assert.equal(layerUrlForPage(null, urls), '');
});

test('a layer is decoded once and then served from the cache', async () => {
  const { create, created } = fakeImages();
  const first = await load('u1', create);
  const second = await load('u1', create);
  assert.equal(first, second);
  assert.deepEqual(created, ['u1']);
});

test('a layer that fails to load gives null so the page still draws', async () => {
  const { create } = fakeImages(['bad']);
  assert.equal(await load('bad', create), null);
  assert.equal(await load('', create), null);
});

test('only the most recent layers stay decoded', async () => {
  const { create, created } = fakeImages();
  for (let i = 0; i < 8; i++) await load(`u${i}`, create);
  await load('u7', create); // still cached
  assert.equal(created.length, 8);
  await load('u0', create); // evicted, decoded again
  assert.equal(created.length, 9);
});

test('the layer is stretched over the whole page', () => {
  const calls = [];
  const ctx = { drawImage: (...args) => calls.push(args) };
  const image = {};
  drawLayer(ctx, image, 1200, 1800);
  drawLayer(ctx, null, 1200, 1800);
  assert.deepEqual(calls, [[image, 0, 0, 1200, 1800]]);
});
