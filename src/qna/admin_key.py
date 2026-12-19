"""Public key used to seal board posts for the admin mailer.

The matching private key stays in the GitHub Actions secret
QNA_ADMIN_PRIVATE_KEY and is not shipped with the app.
"""

ADMIN_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAyf63xNqjJz0aETsF5F6B
CECZQia17Ba5mBHNpf08bho4s0mjnkrYLL++Uqpb4TwtAyGPwr18rHhHGp5dfCei
R/2TjZLvUzT3zWEfSGDzQPhCwtIR5O7N+gV41Iqo60+WVTKjCjQmzkIeg/P8y+/b
3XO/BqF416qZTWav86lRYVUoIhmWK5VPFUzvUWIIj3ydNIXrgAPhe1SI+oIPMIpb
UHGnztuB1ENMVYdTyReGiSOF5uTPiq20ah/IUL9TJQ5qEo+yoJip86HdWW90/Pr/
fVusk6dUsUnLHwFuQwwwBkpJsQyoXYlY55GRVS8owChSiF4UDyN8BzoaTF2qmvrk
cQIDAQAB
-----END PUBLIC KEY-----
"""
