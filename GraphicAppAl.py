import math
import random
from PIL import Image, ImageDraw
import numpy as np
from scipy.spatial import cKDTree

def process_image(input_path, output_path, base_radius=5, min_radius=4):
    # --------------------------------------------------
    # configuration
    # --------------------------------------------------
    max_try = 30

    # convert image into gray image
    # convert input image to the PIL.Image object.
    img = Image.open(input_path).convert("L")
    gray = np.array(img, dtype=float)
    h, w = gray.shape
    gray = gray / 255.0

    # ----------------------------------------
    # edge detection (Sobel-like)
    # ----------------------------------------
    gx = np.zeros_like(gray)
    gy = np.zeros_like(gray)

    #here is the lazy write of gx[y, x] = gray[y, x+1] - gray[y, x-1] for each column of x and same issue for gy
    gx[:, 1:-1] = gray[:, 2:] - gray[:, :-2]
    gy[1:-1, :] = gray[2:, :] - gray[:-2, :]

    edge = np.sqrt(gx**2 + gy**2)
    edge = edge / (edge.max() + 1e-8)

    # ----------------------------------------
    # Poisson Disk Sampling
    # step for it is follow:
    # 1. init a random point and add it into the active_list
    # 2. In the r distance area, we choose a point randomly.
    # If this point don't have any point distance less than r, we put this point and add it to active_list.
    # 3. If we try multiple time and it not work, we just remove it from active_list
    # 4. repeat step 2 and 3, until active_list be empty
    # ----------------------------------------
    cell_size = base_radius / math.sqrt(2)
    grid_w = int(w / cell_size) + 1
    grid_h = int(h / cell_size) + 1
    #here use the grid to speed up the check process of the algorithm and keep point for each grid
    grid = [[None for _ in range(grid_w)] for _ in range(grid_h)]
    points = []
    active_list = []

    def grid_coords(p):
        return int(p[0] / cell_size), int(p[1] / cell_size)

    def in_bounds(p):
        return 0 <= p[0] < w and 0 <= p[1] < h

    def fits(p):
        gx, gy = grid_coords(p)
        for x in range(max(0, gx-2), min(grid_w, gx+3)):
            for y in range(max(0, gy-2), min(grid_h, gy+3)):
                neighbor = grid[y][x]
                if neighbor is not None:
                    dx = neighbor[0] - p[0]
                    dy = neighbor[1] - p[1]
                    if dx*dx + dy*dy < base_radius*base_radius:
                        return False
        return True

    # init
    p0 = (random.uniform(0, w), random.uniform(0, h))
    points.append(p0)
    active_list.append(p0)
    gx, gy = grid_coords(p0)
    grid[gy][gx] = p0

    # generate points
    while active_list:
        idx = random.randint(0, len(active_list)-1)
        base = active_list[idx]
        found = False

        for _ in range(max_try):
            gx, gy = grid_coords(base)
            px = int(base[0])
            py = int(base[1])
            brightness = gray[min(h - 1, py)][min(w - 1, px)]
            density = 1.0 - brightness

            #use the circle function to randomize position and direction of next point
            r = random.uniform(base_radius, base_radius * (1 + density))
            theta = random.uniform(0, 2 * math.pi)
            p = (base[0] + r * math.cos(theta),
                 base[1] + r * math.sin(theta))

            if in_bounds(p) and fits(p):
                points.append(p)
                active_list.append(p)
                gx, gy = grid_coords(p)
                grid[gy][gx] = p
                found = True
                break

        if not found:
            active_list.pop(idx)

    def relax_points(points, gray, iterations=5, STEP=2):
        h, w = gray.shape

        for _ in range(iterations):
            #KD tree is the data structure cut the mutiple points by the area and it will be easier for search point
            tree = cKDTree(points)
            #for each points, acc matrix keep how big area the point effect and how important this point are
            acc = [[0.0, 0.0, 0.0] for _ in points]

            for y in range(0, h, STEP):
                for x in range(0, w, STEP):
                    #if the point is edge and dark, it will be much important in the effect of neighbor point
                    brightness = gray[y, x]
                    edge_strength = edge[y, x]
                    weight = ((1 - brightness) * 0.3 + edge_strength * 0.7) * (STEP * STEP)

                    #here find the idx of current point
                    _, idx = tree.query([x, y])

                    #upload acc for this point
                    acc[idx][0] += x * weight
                    acc[idx][1] += y * weight
                    acc[idx][2] += weight

            #use the acc to upload the change of the point at once
            new_points = []
            for i, (sx, sy, sw) in enumerate(acc):
                #if this point have weight, we treat it as the most important point in the area
                #So we move it to the central of the area it control
                if sw > 0:
                    px, py = points[i]
                    nx = px * 0.5 + (sx / sw) * 0.5
                    ny = py * 0.5 + (sy / sw) * 0.5
                    new_points.append((nx, ny))
                else:
                    new_points.append(points[i])

            points = new_points

        return points

    # ----------------------------------------
    # render
    # ----------------------------------------
    canvas = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    draw = ImageDraw.Draw(canvas, "RGBA")
    points = relax_points(points, gray, iterations=5)

    for p in points:
        x = int(p[0])
        y = int(p[1])

        brightness = gray[y, x]

        big_radius = int(1 + (1 - brightness) ** 1.5 * 6)

        if big_radius < min_radius:
            continue

        radius = 1.5

        alpha = 255

        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=(0, 0, 0, alpha)
        )
    canvas.save(output_path)
    return output_path