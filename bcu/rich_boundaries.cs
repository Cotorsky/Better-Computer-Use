// UTF-16 offsets for TOM. This deliberately supplements the legacy .NET
// Framework StringInfo rules; it is not a full Unicode segmentation engine.
public static class RichBoundaries {
    private static bool Extend(int scalar) {
        return (scalar >= 0x1F3FB && scalar <= 0x1F3FF)  // Emoji skin tones.
            || (scalar >= 0xFE00 && scalar <= 0xFE0F)   // Variation selectors.
            || (scalar >= 0xE0100 && scalar <= 0xE01EF)
            || (scalar >= 0xE0020 && scalar <= 0xE007F); // Tags and CANCEL TAG.
    }

    // Return an error code, or the empty string for two supported boundaries.
    public static string Check(string text, int start, int end) {
        if (text == null || start < 0 || end < start || end > text.Length)
            return "INVALID_RANGE";
        var legal = new bool[text.Length + 1];
        try {
            foreach (int i in System.Globalization.StringInfo.ParseCombiningCharacters(text))
                legal[i] = true;
            legal[0] = legal[text.Length] = true;
            int previous = -1, indicators = 0;
            for (int i = 0; i < text.Length; ) {
                int scalar = System.Char.ConvertToUtf32(text, i);
                bool regional = scalar >= 0x1F1E6 && scalar <= 0x1F1FF;
                // For a run of RI symbols the only internal breaks are between
                // pairs. Two adjacent flags must remain separately selectable.
                if (i > 0 && (Extend(scalar) || scalar == 0x200D || previous == 0x200D
                              || (regional && (indicators & 1) == 1)
                              || (previous == 13 && scalar == 10)))
                    legal[i] = false;
                indicators = regional ? indicators + 1 : 0;
                previous = scalar;
                if (scalar > 0xFFFF) {
                    legal[i + 1] = false;
                    i += 2;
                } else {
                    i++;
                }
            }
        } catch (System.ArgumentException) {
            // A lone surrogate has no unambiguous scalar boundary.
            return "INVALID_CHARACTER_BOUNDARY";
        }
        return legal[start] && legal[end] ? "" : "INVALID_CHARACTER_BOUNDARY";
    }
}
