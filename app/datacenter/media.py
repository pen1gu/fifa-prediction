"""Official public image URLs used by the content pages."""

import re

CHANNELS = {
    "mj": ("https://www.youtube.com/@TV-ge8xo", "https://yt3.googleusercontent.com/g3LBiWA2P7qtVL0AgELZ7fS5GbbE7AocXL-7DjDCVOs9jHQ4gLiPky1Kq5-1ggHwzE7RjgGc=s900-c-k-c0x00ffffff-no-rj"),
    "bank": ("https://www.youtube.com/@%EA%B2%8C%EC%9E%84%ED%95%98%EB%8A%94%EB%B1%85%EC%BB%A4", "https://yt3.googleusercontent.com/FvMQu-hBdGjO25YFO3Wn82N8B9BLr_z4RIzEZhW13UwSqJWTLNf-L-QHj5ELdLQgsoNGt2lY=s900-c-k-c0x00ffffff-no-rj"),
    "buk": ("https://www.youtube.com/@%EC%A1%B4%EC%9E%98%EB%B2%85%EC%9D%B4%EB%B2%85TUBE", "https://yt3.googleusercontent.com/OMDjQj0ZCKykPyxP7AHQP-d7dFbS9hbWd4k9rMqlvMM1dxcl6CyVxAYow6KAq9EdA_KyJuOL=s900-c-k-c0x00ffffff-no-rj"),
    "girl": ("https://www.youtube.com/@%ED%94%BC%ED%8C%8C%EC%86%8C%EB%85%80", "https://yt3.googleusercontent.com/I1T-ySv4Z-6uHarTK8nqJAs4YwswSKad8O5zJ6izzX-Gxi9DIDmk-7jB4lIE9NqSr587avlEsA=s900-c-k-c0x00ffffff-no-rj"),
    "pk": ("https://www.youtube.com/@%EB%91%90%EC%B9%98%EC%99%80%EB%BF%8C%EA%BE%B8", "https://yt3.googleusercontent.com/958vf8iWC9TF2dkCwEFM5dXBaCnKU4dWwtOj3vOdOsAa8Ycl7Cnsj3mEKrtU6825oh_IA4eQ=s900-c-k-c0x00ffffff-no-rj"),
    "info": ("https://www.youtube.com/@%ED%94%BC%ED%8C%8C%EC%A0%95%EB%B3%B4%ED%86%B5", "https://yt3.googleusercontent.com/gzxr-lm7IALv2LAR6kFyhl2xQKk_gyFb9ciUpyQZ8YvXAifmZ7oQcbrDpLJ_kAYElKX7nfRY=s900-c-k-c0x00ffffff-no-rj"),
    "bk": ("https://www.youtube.com/@BBAK-GAME", "https://yt3.googleusercontent.com/kvIbAxOY8oUqdzeiQDsHdP5Vb46eE_pphsQeKkf-8hR2_LP8yEJ_VWSlvYuXJtkJxfANeBU-iA=s900-c-k-c0x00ffffff-no-rj"),
    "yr": ("https://www.youtube.com/@99Ramos", "https://yt3.googleusercontent.com/frAoO2ONfWT9v2m-hzRhNiXOR6i-kAWlsuQ8cm9SM3VzqzwJMSFUFXm2ky0GOLbwwP4fGUcsoQ=s900-c-k-c0x00ffffff-no-rj"),
}

CHANNEL_NAMES = {
    "mj": "엠제이 TV",
    "bank": "게임하는뱅커",
    "buk": "존잘벅이",
    "girl": "피파소녀",
    "pk": "두치와뿌꾸",
    "info": "피파정보통",
    "bk": "빡겜",
    "yr": "양라",
}

PLAYER_PHOTOS = {
    "음바페": "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/playersAction/p854231747_26.png",
    "리베리": "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/playersAction/p877156616.png",
}

_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")


def video_thumbnail(video_id: str) -> str | None:
    if not _VIDEO_ID.fullmatch(video_id):
        return None
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def player_photo(subject: str | None) -> str | None:
    if not subject:
        return None
    return next((url for name, url in PLAYER_PHOTOS.items() if name in subject), None)
