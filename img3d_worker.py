"""Rasmdan 3D buyum (TripoSR). Bu fayl alohida jarayonda, tools/img3d/venv ichidagi Python bilan ishlaydi.
Qora Shahzoda loyihasidan hech narsa import qilmaydi.

  python img3d_worker.py rasm.png chiqish.glb [--res 128]
  python img3d_worker.py --warmup            (modelni oldindan yuklab olish)
  python img3d_worker.py rasm.png chiqish.glb --fake     (faqat quvurni sinash uchun, model kerak emas)
"""
import argparse
import os
import sys
import types


def prog(p, text):
    print(f"PROGRESS {int(p)} {text}", flush=True)


def install_mc_shim():
    """torchmcubes Windows'da qiyin o'rnatiladi: o'rniga scikit-image ishlatamiz.
    torchmcubes vertexlarni (x, y, z) = (oxirgi o'q, o'rta o'q, birinchi o'q) tartibida qaytaradi,
    skimage esa (birinchi, o'rta, oxirgi). Shuning uchun ustunlar teskari qilinadi."""
    import numpy as np
    import torch
    from skimage import measure

    def marching_cubes(vol, thresh):
        a = vol.detach().float().cpu().numpy()
        try:
            verts, faces, _, _ = measure.marching_cubes(a, level=float(thresh))
        except ValueError:                       # sirt topilmadi (hajm butunlay bo'sh/to'la)
            return torch.zeros((0, 3)), torch.zeros((0, 3), dtype=torch.long)
        v = torch.from_numpy(np.ascontiguousarray(verts[:, ::-1])).float()
        f = torch.from_numpy(np.ascontiguousarray(faces).astype(np.int64))
        return v, f

    mod = types.ModuleType("torchmcubes")
    mod.marching_cubes = marching_cubes
    sys.modules["torchmcubes"] = mod


def load_image(path):
    from PIL import Image, ImageOps
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    im.load()
    if max(im.size) > 1600:
        im.thumbnail((1600, 1600))
    return im


def finish_mesh(mesh, out, faces_max):
    """Eng katta bo'lakni qoldiradi, yengillashtiradi va .glb qilib saqlaydi."""
    import numpy as np
    import trimesh
    if len(mesh.faces) == 0:
        raise RuntimeError("Model bo'sh chiqdi. Boshqa rasm sinab ko'ring (buyum aniq, fon sodda bo'lsin).")
    try:
        parts = mesh.split(only_watertight=False)
        if len(parts) > 1:
            parts = sorted(parts, key=lambda m: len(m.faces), reverse=True)
            keep = [p for p in parts if len(p.faces) >= 0.04 * len(parts[0].faces)]
            mesh = trimesh.util.concatenate(keep)
    except Exception:
        pass
    try:
        trimesh.smoothing.filter_taubin(mesh, iterations=6)
    except Exception:
        pass
    if len(mesh.faces) > faces_max:
        try:
            mesh = mesh.simplify_quadric_decimation(face_count=faces_max)
        except Exception as e:                    # fast_simplification yo'q bo'lsa
            print("simplify o'tkazib yuborildi:", e, flush=True)
    mesh.remove_unreferenced_vertices()
    mesh.visual = trimesh.visual.ColorVisuals(mesh)       # rang kerak emas, fayl kichik bo'ladi
    tmp = out + ".part"
    mesh.vertex_normals                                   # normallar hisoblansin (gologramma shaderi uchun kerak)
    mesh.export(tmp, file_type="glb", include_normals=True)
    os.replace(tmp, out)
    return len(mesh.faces)


def fake(out):
    """Modelsiz sinov: ellipsoid + 'qanot' (assimetrik, yo'nalish ko'rinsin)."""
    import numpy as np
    import trimesh
    prog(20, "Sinov rejimi")
    a = trimesh.creation.icosphere(subdivisions=4)
    a.apply_scale([1.4, 0.6, 0.8])
    w = trimesh.creation.box(extents=[0.5, 0.05, 1.8])
    w.apply_translation([0.1, 0, 0])
    m = trimesh.util.concatenate([a, w])
    prog(80, "Saqlanmoqda")
    n = finish_mesh(m, out, 30000)
    prog(100, f"Tayyor ({n} yuz)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image", nargs="?")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--res", type=int, default=0)
    ap.add_argument("--faces", type=int, default=30000)
    ap.add_argument("--warmup", action="store_true")
    ap.add_argument("--fake", action="store_true")
    a = ap.parse_args()

    if a.fake:
        return fake(a.out)

    tdir = os.environ.get("TRIPOSR_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "TripoSR")
    sys.path.insert(0, tdir)
    install_mc_shim()

    import numpy as np
    import torch
    import rembg
    from PIL import Image
    from tsr.system import TSR
    from tsr.utils import remove_background, resize_foreground, to_gradio_3d_orientation

    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    res = a.res or (192 if dev.startswith("cuda") else 112)

    prog(3, "Model yuklanmoqda (birinchi marta uzoqroq)")
    model = TSR.from_pretrained("stabilityai/TripoSR", config_name="config.yaml", weight_name="model.ckpt")
    model.renderer.set_chunk_size(8192)
    model.to(dev)
    prog(20, "Fon olib tashlash modeli")
    sess = rembg.new_session()
    if a.warmup:
        prog(100, f"Tayyor ({dev})")
        return

    prog(28, "Fon olib tashlanmoqda")
    im = remove_background(load_image(a.image), sess)
    im = resize_foreground(im, 0.85)
    arr = np.array(im).astype(np.float32) / 255.0
    arr = arr[:, :, :3] * arr[:, :, 3:4] + (1 - arr[:, :, 3:4]) * 0.5
    im = Image.fromarray((arr * 255.0).astype(np.uint8))

    prog(40, "3D shakl hisoblanmoqda")
    with torch.no_grad():
        codes = model([im], device=dev)
    prog(70, "Sirt yasalmoqda")
    mesh = model.extract_mesh(codes, False, resolution=res)[0]
    mesh = to_gradio_3d_orientation(mesh)
    prog(92, "Tozalanmoqda")
    n = finish_mesh(mesh, a.out, a.faces)
    prog(100, f"Tayyor ({n} yuz)")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                        # noqa
        import traceback
        traceback.print_exc()
        print(f"ERROR {type(e).__name__}: {e}", flush=True)
        sys.exit(1)
