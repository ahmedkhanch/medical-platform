import argparse
import csv
import os
from PIL import Image
import imagehash
from tqdm import tqdm
import numpy as np
from skimage.metrics import structural_similarity as ssim

class UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        if x not in self.parent:
            self.parent[x] = x
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return self.parent[x]

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def all_image_paths(dirs):
    exts = {'.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff'}
    for d in dirs:
        for root, _, files in os.walk(d):
            for f in files:
                if os.path.splitext(f.lower())[1] in exts:
                    yield os.path.join(root, f)


def phash(img_path, hash_size=8):
    try:
        with Image.open(img_path) as im:
            return imagehash.phash(im, hash_size=hash_size)
    except Exception:
        return None


def compute_ssim(a_path, b_path):
    try:
        with Image.open(a_path) as A, Image.open(b_path) as B:
            A = A.convert('L')
            B = B.convert('L')
            # resize to smaller common size to speed up
            size = (256, 256)
            A = np.array(A.resize(size, Image.BILINEAR), dtype=np.float32)
            B = np.array(B.resize(size, Image.BILINEAR), dtype=np.float32)
            val = ssim(A, B)
            return float(val)
    except Exception:
        return 0.0


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--dirs', nargs='+', required=True, help='Directories to scan (recursively)')
    p.add_argument('--out', default='outputs/similar_images.csv', help='Output CSV path')
    p.add_argument('--hash-size', type=int, default=8, help='imagehash phash size (default 8 -> 64-bit)')
    p.add_argument('--threshold', type=int, default=8, help='Hamming distance threshold for phash to consider similar (lower -> stricter)')
    p.add_argument('--ssim-threshold', type=float, default=0.0, help='If >0, compute SSIM and require >= this value')
    args = p.parse_args()

    paths = list(all_image_paths(args.dirs))
    if not paths:
        print('No images found in given directories')
        return

    print(f'Found {len(paths)} images, computing perceptual hashes...')
    hashes = {}
    for path in tqdm(paths):
        h = phash(path, hash_size=args.hash_size)
        hashes[path] = h

    print('Comparing hashes (this is O(n^2) in the worst case)...')
    uf = UnionFind()
    n = len(paths)
    for i in tqdm(range(n)):
        a = paths[i]
        ha = hashes.get(a)
        if ha is None:
            continue
        for j in range(i + 1, n):
            b = paths[j]
            hb = hashes.get(b)
            if hb is None:
                continue
            dist = ha - hb
            if dist <= args.threshold:
                if args.ssim_threshold > 0:
                    val = compute_ssim(a, b)
                    if val >= args.ssim_threshold:
                        uf.union(a, b)
                else:
                    uf.union(a, b)

    # Build groups
    groups = {}
    for pth in paths:
        root = uf.find(pth)
        if root not in groups:
            groups[root] = []
        groups[root].append(pth)

    # Filter out singletons
    clusters = [g for g in groups.values() if len(g) > 1]
    print(f'Found {len(clusters)} groups with >1 similar images')

    os.makedirs(os.path.dirname(args.out) or '.', exist_ok=True)
    with open(args.out, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['group_id', 'image_path'])
        for gid, group in enumerate(clusters, start=1):
            for pth in group:
                writer.writerow([gid, pth])

    print('Wrote results to', args.out)


if __name__ == '__main__':
    main()
