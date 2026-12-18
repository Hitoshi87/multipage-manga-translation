"""RF-DETR runs in its own interpreter. A job directory belongs to one page."""
import os
import sys
import time


def main(weights):
    # The parent limits Tesseract to one thread. It must not serialize Torch too.
    threads = min(4, os.cpu_count() or 1)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", MPLCONFIGDIR=os.getcwd(),
                      OMP_THREAD_LIMIT=str(threads), OMP_NUM_THREADS=str(threads))
    import numpy as np
    import torch
    from rfdetr.config import RFDETRSeg2XLargeConfig
    from rfdetr.models.lwdetr import build_model_from_config
    from safetensors.torch import load_file

    torch.set_num_threads(threads)
    accel = str(os.environ.get("MANGA_ACCEL", "auto")).lower()
    use_mps = (accel in ("auto", "coreml", "mps")
               and getattr(torch.backends, "mps", None) is not None
               and torch.backends.mps.is_available())
    use_cuda = accel in ("auto", "cuda") and torch.cuda.is_available()
    device = "cuda" if use_cuda else ("mps" if use_mps else "cpu")
    use_fp16 = device == "mps" and os.environ.get("MMT_KOHARU_FP16", "").strip() in ("1", "true", "yes")
    config = RFDETRSeg2XLargeConfig(resolution=1920, positional_encoding_size=160,
                                    num_classes=4, num_select=160, pretrain_weights=None, device="cpu")
    model = build_model_from_config(config)
    model.load_state_dict(load_file(weights), strict=True)
    model.eval()
    if device != "cpu":
        try:
            model = model.to(device)
        except Exception:
            device = "cpu"
            use_fp16 = False
            model = model.to("cpu")

    @torch.inference_mode()
    def infer(job):
        nonlocal device, model, use_fp16
        started = time.monotonic()
        canvas = np.load(os.path.join(job, 'image.npy'), allow_pickle=False)
        pixels = canvas.astype(np.float32) / 255.
        pixels -= (.485, .456, .406)
        pixels /= (.229, .224, .225)
        tensor = torch.from_numpy(pixels).permute(2, 0, 1)[None]
        try:
            inp = tensor.to(device) if device != "cpu" else tensor
            if use_fp16:
                with torch.autocast("mps", dtype=torch.float16):
                    pred = model(inp)
            else:
                pred = model(inp)
        except Exception:
            if device == "cpu":
                raise
            device = "cpu"
            use_fp16 = False
            model = model.to("cpu")
            pred = model(tensor)
        pred_logits = pred["pred_logits"].float().cpu()
        pred_boxes = pred["pred_boxes"].float().cpu()
        pred_masks = pred["pred_masks"].float().cpu()
        scores, indices = pred_logits.sigmoid().flatten().topk(160)
        labels = indices % 5
        keep = scores > torch.tensor([.25, .30, .50, .40, 1.])[labels]
        # Forward a narrow set of weaker text masks for title review. The
        # parent checks the unpadded page height and actual contours.
        _, cy, w, h = pred_boxes[0, indices // 5].unbind(-1)
        keep |= (labels == 0) & (scores >= .18) & (cy < .08) & (w >= 3*h)
        ids = indices[keep] // 5
        partial = os.path.join(job, 'pending.npz')
        np.savez(partial, labels=labels[keep].numpy(), scores=scores[keep].numpy(),
                 boxes=pred_boxes[0, ids].numpy(), forward=time.monotonic()-started,
                 masks=pred_masks[0, ids].numpy().astype(np.float16))
        os.replace(partial, os.path.join(job, 'detections.npz'))

    for line in sys.stdin:
        job = line.strip()
        if not job.isalnum():
            raise ValueError('Invalid HighRes job')
        infer(job)


if __name__ == "__main__":
    main(*sys.argv[1:])
