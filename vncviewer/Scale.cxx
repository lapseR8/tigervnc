/* Scale-to-window support for the TigerVNC viewer.
 *
 * This is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 */

#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include <vector>

#include "Scale.h"

void fitSize(int srcW, int srcH, int maxW, int maxH, int* w, int* h)
{
  if ((int64_t)srcW * maxH > (int64_t)srcH * maxW) {
    *w = maxW;
    *h = (int64_t)srcH * maxW / srcW;
  } else {
    *w = (int64_t)srcW * maxH / srcH;
    *h = maxH;
  }

  if (*w < 1)
    *w = 1;
  if (*h < 1)
    *h = 1;
}

int unscaleCoord(int pos, int scaledSize, int srcSize)
{
  int result;

  if (pos < 0)
    return 0;

  result = (2 * (int64_t)pos + 1) * srcSize / (2 * (int64_t)scaledSize);

  return result >= srcSize ? srcSize - 1 : result;
}

void scaleRange(int s0, int s1, int scaledSize, int srcSize,
                int* d0, int* d1)
{
  *d0 = (int64_t)s0 * scaledSize / srcSize;
  *d1 = ((int64_t)s1 * scaledSize + srcSize - 1) / srcSize;
}

void scaleArea(const uint32_t* src, int srcW, int srcH, int srcStride,
               int scaledW, int scaledH,
               int x0, int y0, int x1, int y1,
               uint32_t* dst, int dstStride)
{
  // In units of 1/scaledW of a source pixel, scaled pixel x covers
  // [x*srcW, (x+1)*srcW) and source pixel s covers [s*scaledW,
  // (s+1)*scaledW). The overlap is the weight. Same for rows.

  int width = x1 - x0;
  if ((width <= 0) || (y1 <= y0))
    return;

  std::vector<uint32_t> row(width * 3);
  std::vector<uint64_t> total(width * 3);
  int rowIndex = -1;

  const uint64_t area = (uint64_t)srcW * srcH;

  for (int y = y0; y < y1; y++) {
    int64_t top = (int64_t)y * srcH;
    int64_t bottom = top + srcH;

    total.assign(total.size(), 0);

    for (int sy = top / scaledH; (int64_t)sy * scaledH < bottom; sy++) {
      int64_t rowTop = (int64_t)sy * scaledH;
      int64_t rowBottom = rowTop + scaledH;
      uint32_t wy = (rowBottom < bottom ? rowBottom : bottom) -
                    (rowTop > top ? rowTop : top);

      // Neighbouring output rows often share a source row
      if (sy != rowIndex) {
        const uint8_t* line = (const uint8_t*)(src + (size_t)sy * srcStride);

        for (int x = x0; x < x1; x++) {
          int64_t left = (int64_t)x * srcW;
          int64_t right = left + srcW;
          uint32_t c0 = 0, c1 = 0, c2 = 0;

          for (int sx = left / scaledW; (int64_t)sx * scaledW < right; sx++) {
            int64_t l = (int64_t)sx * scaledW;
            int64_t r = l + scaledW;
            uint32_t wx = (r < right ? r : right) - (l > left ? l : left);

            c0 += line[sx * 4 + 0] * wx;
            c1 += line[sx * 4 + 1] * wx;
            c2 += line[sx * 4 + 2] * wx;
          }

          row[(x - x0) * 3 + 0] = c0;
          row[(x - x0) * 3 + 1] = c1;
          row[(x - x0) * 3 + 2] = c2;
        }

        rowIndex = sy;
      }

      for (int i = 0; i < width * 3; i++)
        total[i] += (uint64_t)row[i] * wy;
    }

    uint8_t* out = (uint8_t*)(dst + (size_t)(y - y0) * dstStride);

    for (int x = 0; x < width; x++) {
      out[x * 4 + 0] = (total[x * 3 + 0] + area / 2) / area;
      out[x * 4 + 1] = (total[x * 3 + 1] + area / 2) / area;
      out[x * 4 + 2] = (total[x * 3 + 2] + area / 2) / area;
      out[x * 4 + 3] = 0xff;
    }
  }
}
