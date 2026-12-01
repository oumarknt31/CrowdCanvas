# Primary sources and how to use them

The architecture in this kit is a proposed engineering design. These sources support components of it; none claims to recover this particular image model's process or guarantee 99% reproduction from two examples.

1. **Adrian Secord, Weighted Voronoi Stippling, NPAR 2002.** Image-weighted point placement is a foundation for expressing tone with controlled distributions. It is not a complete human-motif portrait renderer.
   https://www.cs.ubc.ca/labs/imager/tr/2002/secord2002b/secord.2002b.pdf

2. **Stefan Hiller, Heino Hellwig, Oliver Deussen, Beyond Stippling — Methods for Distributing Objects on the Plane, Computer Graphics Forum 2003.** Extends placement ideas to arbitrary object shapes and orientations, relevant when dots become people or butterflies.
   https://graphics.uni-konstanz.de/publikationen/Hiller2003stipplingMethodsDistributing/Hiller2003stipplingMethodsDistributing.pdf

3. **Zhou Wang, Alan Bovik, Hamid Sheikh, Eero Simoncelli, SSIM project / Image Quality Assessment: From Error Visibility to Structural Similarity, 2004.** Structural similarity is a diagnostic, with scale considerations; it is not a percentage of artistic or identity accuracy.
   https://ece.uwaterloo.ca/~z70wang/research/ssim/

4. **Qt for Python, Getting Started.** Official installation, environment, and desktop UI documentation. Verify dependency compatibility on the actual machine before pinning the application's environment.
   https://doc.qt.io/qtforpython-6/gettingstarted.html

5. **Blender, Rendering features.** Official overview lists orthographic cameras and shadow-catcher support relevant to a local asset pipeline. The build agent should use the installed version's manual/API documentation for exact scripting details.
   https://www.blender.org/features/rendering/

Additional reading for later research, not prerequisites or guarantees:

- Fernando de Goes, Katherine Breeden, Victor Ostromoukhov, Mathieu Desbrun, **Blue Noise through Optimal Transport** (2012): https://geometry.caltech.edu/pubs/dGBOD12.pdf
- Domingo Martín, Germán Arroyo, M. Victoria Luzón, Tobias Isenberg, **Example-Based Stippling using a Scale-Dependent Grayscale Process** (2010): https://pure.rug.nl/ws/files/14401775/2010ProcNPARMartin.pdf

The two additional papers were identified through author/institution listings; the full PDFs were not successfully inspected in this session. They are optional reading, not a basis for claims of implemented or verified behavior.
