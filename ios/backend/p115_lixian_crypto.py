"""115 离线任务（lixian）请求加解密。从 proxy115.py 拆出，纯函数，无网络/全局状态。"""
import base64
import os

_LX_G_KTS = bytes((
    0xf0, 0xe5, 0x69, 0xae, 0xbf, 0xdc, 0xbf, 0x8a, 0x1a, 0x45, 0xe8, 0xbe, 0x7d, 0xa6, 0x73, 0xb8,
    0xde, 0x8f, 0xe7, 0xc4, 0x45, 0xda, 0x86, 0xc4, 0x9b, 0x64, 0x8b, 0x14, 0x6a, 0xb4, 0xf1, 0xaa,
    0x38, 0x01, 0x35, 0x9e, 0x26, 0x69, 0x2c, 0x86, 0x00, 0x6b, 0x4f, 0xa5, 0x36, 0x34, 0x62, 0xa6,
    0x2a, 0x96, 0x68, 0x18, 0xf2, 0x4a, 0xfd, 0xbd, 0x6b, 0x97, 0x8f, 0x4d, 0x8f, 0x89, 0x13, 0xb7,
    0x6c, 0x8e, 0x93, 0xed, 0x0e, 0x0d, 0x48, 0x3e, 0xd7, 0x2f, 0x88, 0xd8, 0xfe, 0xfe, 0x7e, 0x86,
    0x50, 0x95, 0x4f, 0xd1, 0xeb, 0x83, 0x26, 0x34, 0xdb, 0x66, 0x7b, 0x9c, 0x7e, 0x9d, 0x7a, 0x81,
    0x32, 0xea, 0xb6, 0x33, 0xde, 0x3a, 0xa9, 0x59, 0x34, 0x66, 0x3b, 0xaa, 0xba, 0x81, 0x60, 0x48,
    0xb9, 0xd5, 0x81, 0x9c, 0xf8, 0x6c, 0x84, 0x77, 0xff, 0x54, 0x78, 0x26, 0x5f, 0xbe, 0xe8, 0x1e,
    0x36, 0x9f, 0x34, 0x80, 0x5c, 0x45, 0x2c, 0x9b, 0x76, 0xd5, 0x1b, 0x8f, 0xcc, 0xc3, 0xb8, 0xf5,
))
_LX_G_KEY_L = b"x\x06\xadL3\x86]\x18L\x01?F"
_LX_RSA_KEY = b"\x8d\xa5\xa5\x8d"  # 默认 rand_key（16 零字节）对应的固定 XOR 密钥
_LX_RSA_N = 0x8686980c0f5a24c4b9d43020cd2c22703ff3f450756529058b1cf88f09b8602136477198a6e2683149659bd122c33592fdb5ad47944ad1ea4d36c6b172aad6338c3bb6ac6227502d010993ac967d1aef00f0c8e038de2e4d3bc2ec368af2e9f10a6f1eda4f7262f136420c07c331b871bf139f74f3010e3c4fe57df3afb71683
_LX_RSA_E = 0x10001
# 离线 SSP 接口使用安卓客户端 UA；查询/删除接口沿用桌面浏览器 WEB_UA
LIXIAN_UA = {"User-Agent": "Mozilla/5.0 115disk/36.2.28 115Browser/36.2.28 115wangpan_android/36.2.28"}
LIXIAN_APP_VER = "36.2.28"


def _lx_xor(src, key):
    """p115cipher 的 xor()：首段 len(src)&3 字节对齐后，key 按整块循环逐字节异或"""
    out = bytearray()
    i = len(src) & 3
    for a in range(i):
        out.append(src[a] ^ key[a])
    klen = len(key)
    for j in range(i, len(src)):
        out.append(src[j] ^ key[(j - i) % klen])
    return bytes(out)


def _lx_gen_key(rand_key, sk_len=4):
    """由 16 字节 rand_key 派生 XOR 混淆密钥（rsa_gen_key）"""
    xor_key = bytearray(sk_len)
    length = sk_len * (sk_len - 1)
    index = 0
    for i in range(sk_len):
        x = (rand_key[i] + _LX_G_KTS[index]) & 0xFF
        xor_key[i] = _LX_G_KTS[length] ^ x
        length -= sk_len
        index += sk_len
    return bytes(xor_key)


def _lx_rsa_encrypt_blocks(data):
    """明文分块 117 字节，PKCS#1 v1.5 type2 填充后公钥加密为 128 字节块"""
    out = bytearray()
    for off in range(0, len(data), 117):
        chunk = data[off:off + 117]
        m = int.from_bytes(b"\x00" + b"\x02" * (126 - len(chunk)) + b"\x00" + chunk, "big")
        out += pow(m, _LX_RSA_E, _LX_RSA_N).to_bytes(128, "big")
    return bytes(out)


def _lx_rsa_decrypt_blocks(cipher):
    """128 字节密文块用同一公钥做模幂还原（115 用私钥加密响应，公钥即可解）"""
    out = bytearray()
    for off in range(0, len(cipher), 128):
        p = pow(int.from_bytes(cipher[off:off + 128], "big"), _LX_RSA_E, _LX_RSA_N)
        b = p.to_bytes((p.bit_length() + 7) >> 3, "big")
        out += b[b.index(0) + 1:]
    return bytes(out)


def lixian_encrypt(plain):
    """明文 bytes → base64 密文 bytes（每次随机 rand_key）"""
    rand_key = os.urandom(16)
    key = _lx_gen_key(rand_key)
    tmp = _lx_xor(plain, key)[::-1]
    xor_data = rand_key + _lx_xor(tmp, _LX_G_KEY_L)
    return base64.b64encode(_lx_rsa_encrypt_blocks(xor_data))


def lixian_decrypt(cipher_b64):
    """base64 密文 bytes/str → 明文 bytes"""
    # 与 p115cipher.rsa_decrypt 默认路径一致：key_l 由报文内嵌 randkey 派生（12 字节），
    # 最终 XOR 用固定 RSA_KEY（对应默认 16 零字节 rand_key 的特例）
    data = _lx_rsa_decrypt_blocks(base64.b64decode(cipher_b64))
    key_l = _lx_gen_key(data[:16], 12)
    tmp = _lx_xor(data[16:], key_l)[::-1]
    return _lx_xor(tmp, _LX_RSA_KEY)
