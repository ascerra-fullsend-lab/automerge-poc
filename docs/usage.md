# Usage

```python
from app.greet import greet

greet("Ada")         # "Hello, Ada!"
greet("Ada", "fr")   # "Bonjour, Ada!"
```

Supported languages: `en`, `fr`.

An empty name raises `ValueError`, the same as an unknown language.
