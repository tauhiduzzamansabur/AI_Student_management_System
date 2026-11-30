# Face-image decoding and embedding/matching helpers used by enrollment and
# live attendance. Algorithm/tolerance changes affect attendance decisions.
import base64
import io
import math

try:
    import numpy as np
except Exception:
    np = None

try:
    from deepface import DeepFace
    DEEPFACE_AVAILABLE = True
except Exception:
    DeepFace = None
    DEEPFACE_AVAILABLE = False

# Import Pillow (PIL) if available. Keep Image and ImageOps as module-level names used below.
try:
    from PIL import Image, ImageOps
    PIL_AVAILABLE = True
except Exception:
    Image = None
    ImageOps = None
    PIL_AVAILABLE = False

try:
    import face_recognition
    FR_AVAILABLE = True
except Exception:
    face_recognition = None
    FR_AVAILABLE = False

try:
    import cv2
    OPENCV_AVAILABLE = True
except Exception:
    cv2 = None
    OPENCV_AVAILABLE = False


def _pil_image_from_bytes(data: bytes):
    try:
        if Image is None:
            return None
        img = Image.open(io.BytesIO(data))
        try:
            # Apply EXIF orientation if present so rotated uploads are corrected
            if ImageOps is not None:
                img = ImageOps.exif_transpose(img)
        except Exception:
            pass
        return img.convert('RGB')
    except Exception:
        return None


def _np_image_from_pil(pil_img):
    if np is None:
        return None
    return np.array(pil_img)


def _opencv_face_encoding(pil):
    if not OPENCV_AVAILABLE or np is None:
        return None

    image = np.array(pil)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape[:2]
    if min(height, width) < 500:
        scale = 500 / min(height, width)
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    gray = cv2.equalizeHist(gray)
    detection_images = [gray]
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    detection_images.append(blurred)

    faces = []
    for detection_image in detection_images:
        for cascade_name, scale_factor, min_neighbors in (
            ('haarcascade_frontalface_default.xml', 1.08, 3),
            ('haarcascade_frontalface_alt2.xml', 1.08, 3),
            ('haarcascade_profileface.xml', 1.08, 2),
        ):
            cascade = cv2.CascadeClassifier(cv2.data.haarcascades + cascade_name)
            detected = cascade.detectMultiScale(
                detection_image,
                scaleFactor=scale_factor,
                minNeighbors=min_neighbors,
                minSize=(30, 30),
            )
            if len(detected):
                faces.extend(detected)
    if len(faces) == 0:
        return None

    x, y, width, height = max(faces, key=lambda face: face[2] * face[3])
    padding_x = int(width * 0.15)
    padding_y = int(height * 0.2)
    x_start = max(0, x - padding_x)
    y_start = max(0, y - padding_y)
    x_end = min(gray.shape[1], x + width + padding_x)
    y_end = min(gray.shape[0], y + height + padding_y)
    face_crop = gray[y_start:y_end, x_start:x_end]
    face_crop = cv2.resize(face_crop, (64, 64), interpolation=cv2.INTER_AREA)
    face_crop = cv2.equalizeHist(face_crop).astype('float32') / 255.0
    vector = face_crop.flatten()
    norm = np.linalg.norm(vector)
    if norm == 0:
        return None
    return (vector / norm).tolist()


def _opencv_confirmed_crop_encoding(pil):
    """Create a fallback template for a crop already confirmed by browser detection."""
    if not OPENCV_AVAILABLE or np is None:
        return None
    image = np.array(pil)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)
    gray = cv2.equalizeHist(gray).astype('float32') / 255.0
    vector = gray.flatten()
    norm = np.linalg.norm(vector)
    return (vector / norm).tolist() if norm else None


def get_face_encoding_from_bytes(image_bytes, allow_confirmed_crop=False):
    """Return a numeric embedding list and backend name for the first face found in the image.

    Uses DeepFace (Facenet) first, falling back to face_recognition.
    """
    pil = _pil_image_from_bytes(image_bytes)
    if pil is None:
        return None, None

    if DEEPFACE_AVAILABLE:
        try:
            img_np = _np_image_from_pil(pil)
            emb = DeepFace.represent(img_np, model_name='Facenet', enforce_detection=True)
            if isinstance(emb, list) and len(emb) and isinstance(emb[0], dict) and 'embedding' in emb[0]:
                vector = emb[0]['embedding']
            elif isinstance(emb, list) and all(isinstance(x, (int, float)) for x in emb):
                vector = emb
            else:
                vector = emb[0] if isinstance(emb, list) else None
            if vector is not None:
                return [float(x) for x in vector], 'deepface'
        except Exception:
            pass

    if FR_AVAILABLE:
        try:
            img = face_recognition.load_image_file(io.BytesIO(image_bytes))
            encodings = face_recognition.face_encodings(img)
            if not encodings:
                return None, None
            return encodings[0].tolist(), 'face_recognition'
        except Exception:
            return None, None

    if OPENCV_AVAILABLE:
        try:
            encoding = _opencv_face_encoding(pil)
            if encoding:
                return encoding, 'opencv_haar'
        except Exception:
            pass

    if allow_confirmed_crop:
        encoding = _opencv_confirmed_crop_encoding(pil)
        if encoding:
            return encoding, 'opencv_confirmed_crop'

    if not PIL_AVAILABLE:
        raise RuntimeError('Image processing is unavailable. Install Pillow in the active virtual environment.')
    raise RuntimeError('No face was detected. Use a clear, front-facing photo with good lighting and one visible face.')


def compare_encodings(known_encoding, candidate_encoding, tolerance=0.6, method='euclidean'):
    """Return (distance, match_bool)."""
    if not known_encoding or not candidate_encoding or len(known_encoding) != len(candidate_encoding):
        return float('inf'), False

    if np is not None:
        known = np.array(known_encoding, dtype=float)
        cand = np.array(candidate_encoding, dtype=float)
    else:
        known = [float(value) for value in known_encoding]
        cand = [float(value) for value in candidate_encoding]

    if method == 'cosine':
        if np is not None:
            dot = np.dot(known, cand)
            kn = np.linalg.norm(known)
            cn = np.linalg.norm(cand)
        else:
            dot = sum(left * right for left, right in zip(known, cand))
            kn = math.sqrt(sum(value * value for value in known))
            cn = math.sqrt(sum(value * value for value in cand))
        if kn == 0 or cn == 0:
            return float('inf'), False
        cosine_sim = dot / (kn * cn)
        distance = 1.0 - float(cosine_sim)
    else:
        if np is not None:
            distance = float(np.linalg.norm(known - cand))
        else:
            distance = math.sqrt(sum((left - right) ** 2 for left, right in zip(known, cand)))
    return distance, (distance <= tolerance)


def decode_base64_image(data_uri: str):
    # data URI like: data:image/jpeg;base64,/9j/4AAQ...
    if data_uri.startswith('data:'):
        header, b64 = data_uri.split(',', 1)
    else:
        b64 = data_uri
    try:
        return base64.b64decode(b64)
    except Exception:
        return None
