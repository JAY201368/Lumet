from .models import LumixCameraProfile
from .cameras.s5m2 import S5M2CameraProfile
from .cameras.s9 import S9CameraProfile


class LumixModelRegistry:
    def __init__(self):
        self._models = {}

    def register(self, profile: LumixCameraProfile):
        self._models[profile.model_id] = profile

    def get(self, model_id: str) -> LumixCameraProfile:
        try:
            return self._models[model_id]
        except KeyError as exc:
            raise ValueError(f'Unsupported Lumix camera model: {model_id}') from exc

    def has(self, model_id: str) -> bool:
        return model_id in self._models

    def list_models(self) -> list[LumixCameraProfile]:
        return list(self._models.values())

    def default_model_id(self) -> str:
        if not self._models:
            raise ValueError('No Lumix camera profiles registered')
        return next(iter(self._models))


def default_model_registry() -> LumixModelRegistry:
    registry = LumixModelRegistry()
    registry.register(S5M2CameraProfile())
    registry.register(S9CameraProfile())
    return registry
