/* Scale-to-window support for the TigerVNC viewer.
 *
 * This is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 */

#ifndef __SCALE_H__
#define __SCALE_H__

#include <stdint.h>

// Largest size with the aspect ratio of srcW x srcH that fits in maxW x maxH
void fitSize(int srcW, int srcH, int maxW, int maxH, int* w, int* h);

// Source coordinate under the centre of a scaled pixel, clamped to the image
int unscaleCoord(int pos, int scaledSize, int srcSize);

// Scaled pixels [*d0, *d1) that are affected by source pixels [s0, s1)
void scaleRange(int s0, int s1, int scaledSize, int srcSize,
                int* d0, int* d1);

// Area-averaged scaling of a 32 bpp image to scaledW x scaledH. Only the
// rectangle [x0, x1) x [y0, y1) of the scaled image is produced, and dst
// points at where pixel (x0, y0) should be written. Strides are in pixels.
void scaleArea(const uint32_t* src, int srcW, int srcH, int srcStride,
               int scaledW, int scaledH,
               int x0, int y0, int x1, int y1,
               uint32_t* dst, int dstStride);

#endif
