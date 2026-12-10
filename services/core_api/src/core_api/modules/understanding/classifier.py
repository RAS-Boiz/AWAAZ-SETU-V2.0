"""Embedding classifier: each category is the average vector of its example sentences;
a complaint is scored by cosine similarity to each category (Devanagari, Roman Hindi, English).
"""

from dataclasses import dataclass

import numpy as np

from awaaz_contracts.models import Category
from core_api.embeddings import embedder

EXAMPLES: dict[Category, tuple[str, ...]] = {
    Category.POTHOLE: (
        "सड़क पर बहुत बड़ा गड्ढा है",
        "मेन रोड पर गड्ढे हो गए हैं, गाड़ियाँ फँस रही हैं",
        "सड़क टूट गई है, चलना मुश्किल है",
        "गली की सड़क पूरी उखड़ गई है",
        "road pe bahut bada gaddha hai",
        "sadak toot gayi hai bike wale gir rahe hain",
        "hamari gali mein khadda ho gaya hai",
        "road ki halat bahut kharab hai gaddhe hi gaddhe",
        "there is a big pothole on the main road",
        "the road is broken and full of potholes",
        "a deep crater has formed in the middle of the street",
        "the tar road has caved in near the junction",
    ),
    Category.WATER: (
        "तीन दिन से पानी नहीं आ रहा है",
        "नल में गंदा पानी आ रहा है",
        "पानी की पाइपलाइन फट गई है",
        "पीने के पानी की सप्लाई बंद है",
        "do din se nal mein paani nahi aaya",
        "pipeline leak ho rahi hai paani beh raha hai",
        "paani ki supply bahut kam aati hai",
        "peene ka paani kaala aa raha hai",
        "there has been no water supply for three days",
        "the water pipe is leaking on the road",
        "tap water is dirty and smells bad",
        "we are not getting drinking water in our area",
    ),
    Category.GARBAGE: (
        "कचरा कई दिनों से नहीं उठाया गया",
        "सड़क के किनारे कूड़े का ढेर लगा है",
        "कचरे की गाड़ी नहीं आ रही है",
        "यहाँ लोग कचरा फेंक रहे हैं, बहुत बदबू है",
        "yahan kachra pada hua hai koi nahi uthata",
        "kooda gaadi teen din se nahi aayi",
        "gali mein kachre ka dher lag gaya hai",
        "safai wala aata hi nahi bahut gandagi hai",
        "garbage has not been collected for a week",
        "there is a pile of trash on the street corner",
        "people are dumping waste in the empty plot",
        "the dustbin is overflowing and smells",
    ),
    Category.STREETLIGHT: (
        "स्ट्रीट लाइट खराब है, रात को अंधेरा रहता है",
        "गली की बत्ती कई दिनों से बंद है",
        "खंभे की लाइट जल नहीं रही",
        "सड़क पर लाइट नहीं है, डर लगता है",
        "street light kharab hai raat ko andhera",
        "gali ki batti band hai",
        "pole ki light nahi jal rahi",
        "hamare area mein saari lights band hain",
        "the street light is not working",
        "the lamp post has been off for a week",
        "it is completely dark at night, no street lights",
        "the street light keeps flickering",
    ),
    Category.DRAIN: (
        "नाली जाम है, पानी सड़क पर भर गया है",
        "गटर का पानी घरों में आ रहा है",
        "नाला ओवरफ्लो हो रहा है, बहुत बदबू है",
        "मैनहोल का ढक्कन टूटा है",
        "naali band hai ganda paani beh raha hai",
        "gutter overflow ho raha hai",
        "baarish mein poora road pe paani bhar jaata hai",
        "drain choke ho gaya hai mosquito bahut hain",
        "the drain is blocked and overflowing",
        "sewage water is flowing on the road",
        "the manhole is open and dangerous",
        "the street gets waterlogged after rain",
    ),
}


@dataclass(frozen=True)
class Prediction:
    category: Category
    score: float  # cosine similarity of the best category
    margin: float  # lead over the second best


class Classifier:
    def __init__(self) -> None:
        self._centroids: dict[Category, np.ndarray] | None = None

    def _build(self) -> dict[Category, np.ndarray]:
        centroids = {}
        for category, sentences in EXAMPLES.items():
            mean = np.mean(embedder.embed_sync(list(sentences)), axis=0)
            centroids[category] = mean / (np.linalg.norm(mean) or 1.0)
        return centroids

    def predict_vector(self, vector: np.ndarray) -> Prediction | None:
        if self._centroids is None:
            if not embedder.ready:
                return None
            self._centroids = self._build()
        scores = sorted(
            ((float(vector @ c), cat) for cat, c in self._centroids.items()), reverse=True
        )
        (best, cat), (second, _) = scores[0], scores[1]
        return Prediction(cat, best, best - second)


classifier = Classifier()
