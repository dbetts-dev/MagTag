import json

class _Config:
    def __init__(self):
        try:
            f = open('config.json')
            d = json.load(f)
            f.close()
        except OSError:
            raise OSError('config.json not found on device filesystem')
        except ValueError:
            raise ValueError('config.json is malformed JSON')
        for k, v in d.items():
            setattr(self, k, v)

cfg = _Config()
