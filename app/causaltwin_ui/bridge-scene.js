// Representative geometry in arbitrary scene units. The planner does not supply a mesh.
const studyBay = {id: "bay", type: "Investigation bay", group: "Study area"};
const bayAnchor = [-6, 6.3, 0];
const add = (a, b) => a.map((v, i) => v + b[i]);
const sub = (a, b) => a.map((v, i) => v - b[i]);
const scale = (a, k) => a.map((v) => v * k);
const dot = (a, b) => a.reduce((sum, v, i) => sum + v * b[i], 0);
const cross = (a, b) => [a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]];
const unit = (v) => scale(v, 1 / Math.hypot(...v));
const mix = (a, b, t) => a.map((v, i) => v + t * (b[i] - v));
const clamp = (v, low, high) => Math.max(low, Math.min(high, v));
const colors = {
  steel: [.53, .59, .57], gusset: [.39, .44, .43], concrete: [.70, .67, .59],
  joint: [.49, .47, .42], road: [.31, .33, .32], paint: [.77, .72, .55],
  rail: [.58, .60, .53], ground: [.217, .25, .25], grid: [.255, .29, .287],
  guide: [.295, .33, .32], shadow: [.13, .16, .16],
};
const defaultScene = {
  colors, background: colors.ground, canvasBackground: "#373f3f",
  highlight: [.85, .48, .29], dim: [.22, .25, .25], lightLevels: [.56, .47, .10],
};
const matteGround = [.094, .098, .091];
const matteScene = {
  ...defaultScene, background: matteGround, canvasBackground: "#181917",
  colors: {...colors, ground: matteGround, grid: [.125, .13, .12], guide: [.125, .13, .12], shadow: [.066, .068, .063]},
};
const investigationScene = {
  ...matteScene, wireframe: true, background: [.043, .063, .086], canvasBackground: "#0b1016",
  highlight: [.42, .55, .64], dim: [.14, .19, .23], lightLevels: [.77, .18, 0],
  colors: {
    ...matteScene.colors, ground: [.043, .063, .086], grid: [.073, .095, .124], guide: [.089, .112, .143],
    steel: [.23, .30, .36], gusset: [.19, .25, .30], concrete: [.21, .27, .31],
    joint: [.20, .27, .32], road: [.16, .21, .25], paint: [.18, .23, .27], rail: [.24, .31, .36],
  },
};
const graphite = [20/255, 20/255, 19/255];
const titanium = [87/255, 83/255, 78/255];
const dolphinScene = {
  ...investigationScene, background: graphite, canvasBackground: "#141413",
  highlight: [234/255, 88/255, 12/255], dim: [.22, .21, .20], lightLevels: [.69, .24, .025],
  key: [1, 251/255, 235/255], rim: [203/255, 213/255, 225/255], emission: .38,
  colors: {
    ...matteScene.colors, ground: graphite, guide: [.20, .196, .184], grid: [.20, .196, .184],
    steel: titanium, gusset: titanium, concrete: [.34, .32, .30],
    joint: titanium, road: [.27, .26, .24], paint: titanium, rail: titanium,
  },
};
const light = unit([-4, 8, 5]);
const degrees = Math.PI / 180;
const focal = 1 / Math.tan(21 * degrees);

function bridgeGeometry({colors}) {
  const faces = [];
  const components = new Map([[studyBay.id, {...studyBay, index: 1, points: []}]]);
  function part(id, type, group) {
    const component = {id, type, group, index: components.size + 1, points: []};
    components.set(id, component);
    return component;
  }
  function box(center, axes, sizes, material, component = null, bay = false) {
    const color = colors[material];
    for (const [i, j, k] of [[0, 1, 2], [1, 2, 0], [2, 0, 1]]) {
      for (const sign of [-1, 1]) {
        const normal = scale(axes[i], sign);
        const origin = add(center, scale(normal, sizes[i] / 2));
        const u = scale(axes[j], sizes[j] / 2);
        const v = scale(axes[k], sizes[k] / 2);
        const points = [sub(sub(origin, u), v), add(sub(origin, v), u), add(add(origin, u), v), add(sub(origin, u), v)];
        if (sign < 0) points.reverse();
        faces.push({points, normal, color, material, component, bay});
        component?.points.push(...points);
        if (bay) components.get("bay").points.push(...points);
      }
    }
  }
  function block(center, sizes, material, component, bay) {
    box(center, [[1,0,0], [0,1,0], [0,0,1]], sizes, material, component, bay);
  }
  function beam(a, b, width, depth, material, component, bay = false) {
    const axis = unit(sub(b, a));
    const reference = Math.abs(axis[2]) > .95 ? [0, 1, 0] : [0, 0, 1];
    const side = unit(cross(axis, reference));
    box(mix(a, b, .5), [axis, side, cross(axis, side)], [Math.hypot(...sub(b, a)), width, depth],
      material, component, bay);
  }

  block([0,-.10,0], [80,.16,80], "ground");
  for (let n = -32; n <= 32; n += 2) {
    const material = n % 8 === 0 ? "guide" : "grid";
    block([n,-.012,0], [.018,.008,64], material);
    block([0,-.011,n], [64,.008,.018], material);
  }

  const stations = [-12, -8, -4, 0, 4, 8, 12];
  const height = 3.8;
  const roof = 7.4;
  const halfWidth = 2.35;
  const ordinal = (i) => String(i + 1).padStart(2, "0");
  for (let i = 0; i < stations.length - 1; i++) {
    const x = stations[i];
    const end = stations[i + 1];
    const bay = i === 1;
    const station = ordinal(i);
    const deck = part("DK-" + station, "Deck section", "Deck and railings");
    block([(x+end)/2,3.67,0], [3.98,.33,5.05], "concrete", deck, bay);
    block([(x+end)/2,3.855,0], [3.98,.07,4.62], "road", deck, bay);
    for (const offset of [1, 3]) block([x+offset,3.895,0], [.72,.008,.045], "paint", deck, bay);
    for (const [side, sideID] of [[-1, "A"], [1, "B"]]) {
      const z = side * halfWidth;
      const suffix = sideID + "-" + station;
      const lower = part("LC-" + suffix, "Lower chord segment", "Truss members");
      beam([x,height,z], [end,height,z], .37,.29,"steel",lower,bay);
      if (i > 0 && i < 5) {
        const upper = part("UC-" + suffix, "Upper chord segment", "Truss members");
        beam([x,roof,z], [end,roof,z], .34,.28,"steel",upper,bay);
      }
      const diagonal = i < 3 ? [[x,height,z], [end,roof,z]] : [[x,roof,z], [end,height,z]];
      beam(...diagonal,.23,.23,"steel",part("DG-" + suffix, "Diagonal truss member", "Truss members"),bay);
      const rail = part("RL-" + suffix, "Guardrail section", "Deck and railings");
      block([(x+end)/2,4.51,side*2.49], [4,.08,.095], "rail", rail, bay);
      for (const offset of [.25, 1.55, 2.85]) block([x+offset,4.17,side*2.49], [.07,.71,.07], "rail", rail, bay);
    }
    if (i > 0 && i < 5) {
      const braceA = part("CB-A-" + station, "Overhead cross-brace", "Truss members");
      const braceB = part("CB-B-" + station, "Overhead cross-brace", "Truss members");
      beam([x,roof,-halfWidth], [end,roof,halfWidth], .10,.12,"gusset",braceA,bay);
      beam([x,roof,halfWidth], [end,roof,-halfWidth], .10,.12,"gusset",braceB,bay);
    }
  }
  stations.forEach((x, i) => {
    const bay = i === 1 || i === 2;
    const station = ordinal(i);
    block([x,3.45,0], [.28,.35,5.14], "gusset", part("FB-" + station, "Floor beam", "Deck and railings"), bay);
    if (i === 0 || i === stations.length - 1) return;
    const strut = part("TS-" + station, "Transverse strut", "Truss members");
    beam([x,roof,-halfWidth], [x,roof,halfWidth], .22,.22,"steel",strut,bay);
    for (const [z, sideID] of [[-halfWidth, "A"], [halfWidth, "B"]]) {
      const suffix = sideID + "-" + station;
      const vertical = part("VM-" + suffix, "Vertical truss member", "Truss members");
      beam([x,height,z], [x,roof,z], .22,.25,"steel",vertical,bay);
      for (const [y, joint] of [[height, "L"], [roof, "U"]]) {
        const gusset = part("GP-" + joint + "-" + suffix, "Gusset plate assembly", "Connections");
        block([x,y,z], [.50,.43,.32], "gusset", gusset, bay);
        for (const dx of [-.13,.13]) block([x+dx,y,z + Math.sign(z)*.175], [.055,.055,.045], "rail", gusset, bay);
      }
    }
  });
  for (const [x, id] of [[-12, "AB-01"], [12, "AB-02"]]) {
    const abutment = part(id, "Concrete abutment", "Supports");
    block([x, .2, 0], [2.8,.40,6.1], "joint", abutment);
    block([x, 1.66, 0], [1.8,2.86,5.45], "concrete", abutment);
    block([x, 3.18, 0], [2.15,.35,5.7], "concrete", abutment);
  }
  for (const [x, id] of [[-4, "PR-01"], [4, "PR-02"]]) {
    const pier = part(id, "Concrete pier assembly", "Supports");
    block([x,.17,0], [2.25,.34,5.30], "joint", pier);
    for (const z of [-1.68,1.68]) block([x,1.63,z], [1.10,2.92,1.04], "concrete", pier);
    block([x,3.12,0], [1.30,.44,5.20], "concrete", pier);
    for (const [z, side] of [[-1.9,"A"], [1.9,"B"]]) {
      block([x,3.39,z], [.50,.18,.55], "gusset", part("BR-" + id + "-" + side, "Bearing", "Supports"));
    }
  }

  const shadow = faces.filter(({component, normal}) => component && normal[1] > -.7).map(({points}) => ({
    points: points.map(([x,y,z]) => [x - y*light[0]/light[1], .002, z - y*light[2]/light[1]]),
    normal: [0,1,0], color: colors.shadow, material: "shadow", component: "", bay: false,
  }));
  const ground = faces.filter(({component}) => !component);
  const structure = faces.filter(({component}) => component);
  return {ground: [...ground, ...shadow], structure, components, points: structure.flatMap((face) => face.points)};
}

function cameraBasis(view, aspect) {
  const [angle, pitch, distance, ...target] = view;
  const eye = add(target, [Math.sin(angle)*Math.cos(pitch)*distance, Math.sin(pitch)*distance, Math.cos(angle)*Math.cos(pitch)*distance]);
  const forward = unit(sub(target, eye));
  const right = unit(cross(forward, [0,1,0]));
  return {eye, forward, right, up: cross(right, forward), aspect};
}

function createWebGL(canvas, geometry, scene) {
  const gl = canvas.getContext("webgl", {antialias: true, alpha: false});
  if (!gl) return null;
  function compile(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
    return shader;
  }
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, `
    attribute vec3 position, normal, color;
    attribute float component, bay, unlit;
    uniform vec3 eye, forward, right, up, lightDirection, highlight, dim, lightLevels, keyTint, rimTint;
    uniform float aspect, focal, selection, emission;
    varying vec3 shade;
    void main() {
      vec3 relative = position - eye;
      float z = dot(relative, forward);
      gl_Position = vec4(dot(relative,right)*focal/aspect, dot(relative,up)*focal, 1.0126*z - 1.0063, z);
      bool selected = selection == 1.0 ? bay > 0.5 : selection > 1.0 && component == selection;
      vec3 base = selected ? highlight : color;
      float diffuse = lightLevels.x + lightLevels.y*max(0.0, dot(normal,lightDirection));
      vec3 reflected = reflect(-lightDirection,normal);
      float specular = lightLevels.z*pow(max(0.0,dot(reflected,normalize(-relative))),18.0);
      vec3 lit = base * diffuse * keyTint + specular * rimTint;
      if (selected && bay > 0.5) lit += emission * highlight * 0.15;
      if (selection > 0.0 && component > 0.0 && !selected) lit = mix(lit, dim, .23);
      shade = mix(lit, color, unlit);
    }`));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, `
    precision mediump float;
    varying vec3 shade;
    void main() { gl_FragColor = vec4(shade,1.0); }`));
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  const data = [];
  const faces = scene.wireframe
    ? [...geometry.ground.filter((face) => face.material === "guide" && face.normal[1] > 0), ...geometry.structure]
    : [...geometry.ground, ...geometry.structure];
  const corners = scene.wireframe ? [0,1,1,2,2,3,3,0] : [0,1,2,0,2,3];
  for (const face of faces) {
    for (const corner of corners) {
      data.push(...face.points[corner], ...face.normal, ...face.color, face.component?.index || 0,
        Number(face.bay), Number(!face.component));
    }
  }
  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW);
  let offset = 0;
  for (const [name, size] of [["position",3],["normal",3],["color",3],["component",1],["bay",1],["unlit",1]]) {
    const index = gl.getAttribLocation(program, name);
    gl.enableVertexAttribArray(index);
    gl.vertexAttribPointer(index, size, gl.FLOAT, false, 48, offset * 4);
    offset += size;
  }
  const uniforms = Object.fromEntries(["eye","forward","right","up","aspect","focal","selection","lightDirection","highlight","dim","lightLevels","keyTint","rimTint","emission"]
    .map((name) => [name, gl.getUniformLocation(program,name)]));
  gl.uniform3fv(uniforms.lightDirection, light);
  gl.uniform3fv(uniforms.highlight, scene.highlight);
  gl.uniform3fv(uniforms.dim, scene.dim);
  gl.uniform3fv(uniforms.lightLevels, scene.lightLevels);
  gl.uniform3fv(uniforms.keyTint, scene.key || [1,1,1]);
  gl.uniform3fv(uniforms.rimTint, scene.rim || [1,1,1]);
  gl.uniform1f(uniforms.emission, scene.emission || 0);
  gl.uniform1f(uniforms.focal, focal);
  gl.enable(gl.DEPTH_TEST);
  gl.clearColor(...scene.background,1);
  return (camera, selected) => {
    gl.viewport(0,0,canvas.width,canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    for (const name of ["eye","forward","right","up"]) gl.uniform3fv(uniforms[name],camera[name]);
    gl.uniform1f(uniforms.aspect,camera.aspect);
    gl.uniform1f(uniforms.selection,selected?.index || 0);
    gl.drawArrays(scene.wireframe ? gl.LINES : gl.TRIANGLES,0,data.length / 12);
  };
}

function createCanvasFallback(canvas, geometry, scene) {
  const context = canvas.getContext("2d");
  if (!context) return null;
  return (camera, selected) => {
    const {width, height} = canvas;
    const {eye, forward, right, up} = camera;
    const project = (point) => {
      const relative = sub(point, eye);
      const depth = Math.max(.5,dot(forward,relative));
      return [width/2 + dot(right,relative)*focal*height/(2*depth),
        height/2 - dot(up,relative)*focal*height/(2*depth), depth];
    };
    function paint(face, points) {
      const highlighted = selected?.id === "bay" ? face.bay : Boolean(selected && selected === face.component);
      const base = highlighted ? scene.highlight : face.color;
      const [ambient, directional] = scene.lightLevels;
      const diffuse = face.component ? ambient + directional*Math.max(0,dot(face.normal, light)) : 1;
      let tone = scale(base,diffuse);
      if (scene.key && face.component) {
        tone = tone.map((v,i) => v * scene.key[i] + (highlighted && face.bay ? scene.emission * scene.highlight[i] * .15 : 0));
      }
      if (selected && face.component && !highlighted) tone = mix(tone,scene.colors.ground,.23);
      const color = "rgb(" + tone.map((v)=>Math.round(v*255)).join(",") + ")";
      context.beginPath();
      context.moveTo(...points[0].slice(0,2));
      points.slice(1).forEach(([x,y]) => context.lineTo(x,y));
      context.closePath();
      if (scene.wireframe) {
        context.strokeStyle = color;
        context.lineWidth = 1;
        context.stroke();
      } else {
        context.fillStyle = color;
        context.fill();
      }
    }
    context.fillStyle = scene.canvasBackground;
    context.fillRect(0,0,width,height);
    for (const face of geometry.ground) {
      if ((scene.wireframe ? face.material === "guide" : face.material !== "ground") && face.normal[1] > 0) {
        paint(face,face.points.map(project));
      }
    }
    const visible = geometry.structure.filter(({normal,points}) => dot(normal,sub(eye,points[0])) > 0);
    const projected = visible.map((face) => {
      const points = face.points.map(project);
      return {face,points,depth: points.reduce((sum, point) => sum + point[2], 0)};
    });
    projected.sort((a,b) => b.depth-a.depth);
    for (const {face,points} of projected) paint(face, points);
  };
}

function hitTest(camera, point, faces) {
  const ray = unit(add(camera.forward, add(scale(camera.right, point[0]*camera.aspect/focal), scale(camera.up, point[1]/focal))));
  let nearest = Infinity;
  let component = null;
  for (const face of faces) {
    const [a,b,,d] = face.points;
    const facing = dot(face.normal,ray);
    if (facing >= -.00001) continue;
    const distance = dot(face.normal,sub(a,camera.eye)) / facing;
    if (distance <= 0 || distance >= nearest) continue;
    const hit = sub(add(camera.eye,scale(ray,distance)),a);
    const u = sub(b,a);
    const v = sub(d,a);
    if (dot(hit,u) < 0 || dot(hit,u) > dot(u,u) || dot(hit,v) < 0 || dot(hit,v) > dot(v,v)) continue;
    nearest = distance;
    component = face.component;
  }
  return component;
}

function mount(root) {
  let canvas = root.querySelector("canvas");
  const inspector = root.querySelector(".inspector");
  const details = inspector.querySelector("details");
  const identity = root.querySelector("[data-component-id]");
  const title = root.querySelector("#component-title");
  const content = root.querySelector("[data-inspector-content]");
  const picker = root.querySelector("[data-picker]");
  const pickerMenu = picker.closest("details");
  const marker = root.querySelector("[data-bay-marker]");
  const placeholder = root.querySelector(".drawing-fallback");
  const expand = root.querySelector("[data-expand]");
  const outside = document.querySelectorAll(".site-header, .skip-link, .dossier");
  function setExpanded(expanded) {
    if (!expand) return;
    root.classList.toggle("is-expanded",expanded);
    expand.setAttribute("aria-expanded",String(expanded));
    expand.textContent = expanded ? "Exit expanded view" : "Expand view";
    outside.forEach((item) => { item.inert = expanded; });
  }
  expand?.addEventListener("click", () => setExpanded(!root.classList.contains("is-expanded")));
  for (const link of root.querySelectorAll(".dossier-link, .inspector-record")) {
    link.addEventListener("click", () => setExpanded(false));
  }
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const scene = root.closest(".dolphin") ? dolphinScene : root.closest(".structural-matte") ? investigationScene : defaultScene;
  const geometry = bridgeGeometry(scene);
  const {components} = geometry;
  const groups = new Map();
  for (const component of components.values()) {
    if (!groups.has(component.group)) {
      const group = document.createElement("optgroup");
      group.label = component.group;
      groups.set(component.group, group);
      picker.append(group);
    }
    const label = component.id === "bay" ? component.type : component.id + " · " + component.type;
    groups.get(component.group).append(new Option(label, component.id));
  }

  let draw;
  try {
    draw = createWebGL(canvas,geometry,scene);
  } catch {
    const replacement = canvas.cloneNode();
    canvas.replaceWith(replacement);
    canvas = replacement;
  }
  const renderer = draw ? "webgl" : "canvas";
  draw ||= createCanvasFallback(canvas,geometry,scene);
  if (draw) root.dataset.renderer = renderer;
  let selected = null;
  let bayContent = [];
  let asset = "";
  let mode = "orbit";
  let view, goal, camera, drag, framing = null, frame = 0;
  const spanFraming = root.dataset.cameraFraming === "bridge-span";
  const initialPitch = spanFraming ? .22 : .40;
  const bridgeHeight = spanFraming ? .94 : .64;

  function fit(component, angle, pitch) {
    const aspect = Math.max(.35, canvas.clientWidth / Math.max(canvas.clientHeight, 1));
    const points = component?.points || geometry.points;
    const min = points[0].slice();
    const max = points[0].slice();
    for (const point of points) {
      for (let i = 0; i < 3; i++) {
        min[i] = Math.min(min[i],point[i]);
        max[i] = Math.max(max[i],point[i]);
      }
    }
    const target = mix(min,max,.5);
    const {forward,right,up} = cameraBasis([angle,pitch,1,...target],aspect);
    let distance = component ? 10 : 15;
    for (const point of points) {
      const offset = sub(point,target);
      distance = Math.max(distance,
        Math.abs(dot(offset,right))*focal/(aspect*.82) - dot(offset,forward),
        Math.abs(dot(offset,up))*focal/(component ? .53 : bridgeHeight) - dot(offset,forward));
    }
    // Keep neighbouring members visible when inspecting a small assembly.
    if (component) distance = Math.max(distance, Math.min(18, 15 / aspect));
    return [angle,pitch,distance,...target];
  }

  function invalidate() {
    if (draw && !frame) frame = requestAnimationFrame(render);
  }

  function positionMarker(width, height) {
    const offset = sub(bayAnchor,camera.eye);
    const depth = dot(offset,camera.forward);
    const x = .5 + dot(offset,camera.right)*focal/(2*depth*camera.aspect);
    const y = .5 - dot(offset,camera.up)*focal/(2*depth);
    marker.hidden = depth <= 0 || x < .08 || x > .92 || y < .18 || y > .86;
    if (!marker.hidden) {
      marker.style.left = x*width + "px";
      marker.style.top = y*height + "px";
    }
  }

  function render() {
    frame = 0;
    const ratio = Math.min(devicePixelRatio || 1,1.6);
    const width = Math.round(canvas.clientWidth * ratio);
    const height = Math.round(canvas.clientHeight * ratio);
    if (!width || !height) return;
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    view = motion.matches ? goal.slice() : mix(view,goal,.23);
    const moving = view.some((value,i) => Math.abs(value-goal[i]) > .002);
    if (!moving) view = goal.slice();
    camera = cameraBasis(view,width/height);
    draw(camera,selected || (scene.wireframe ? components.get("bay") : null));
    positionMarker(canvas.clientWidth,canvas.clientHeight);
    if (moving) invalidate();
  }

  function showInspector() {
    if (!selected) return;
    if (selected.id === "bay") {
      identity.textContent = asset ? "Replay asset " + asset : "Synthetic one-bay model";
      content.replaceChildren(...bayContent);
      if (!bayContent.length) content.textContent = "Bay evidence is unavailable until the planner returns a result.";
    } else {
      identity.textContent = "Geometry ID " + selected.id;
      const note = document.createElement("p");
      note.textContent = "No modeled evidence for this component";
      content.replaceChildren(note);
    }
    title.textContent = selected.type;
  }

  function select(component) {
    selected = component;
    picker.value = component?.id || "";
    marker.setAttribute("aria-pressed",String(component?.id === "bay"));
    inspector.hidden = !component;
    inspector.toggleAttribute("data-bay-selected", component?.id === "bay");
    if (component) {
      details.open = true;
      showInspector();
      framing = component;
      goal = fit(component,goal[0],goal[1]);
    } else {
      framing = null;
      goal = fit(null,goal[0],goal[1]);
    }
    invalidate();
  }

  function closeInspector() {
    if (!selected) return;
    select(null);
    (draw ? canvas : pickerMenu.querySelector("summary")).focus();
  }

  function updateBay(nodes, assetId) {
    bayContent = nodes;
    asset = assetId || "";
    marker.textContent = asset || "Study bay";
    marker.setAttribute("aria-label", asset ? "Inspect study bay " + asset : "Inspect study bay");
    if (selected?.id === "bay") showInspector();
  }

  picker.addEventListener("change", () => {
    select(components.get(picker.value) || null);
    pickerMenu.open = false;
    pickerMenu.querySelector("summary").focus();
  });
  function focusStudyBay() {
    select(components.get("bay"));
  }
  function clearSelection() {
    select(null);
  }
  marker.addEventListener("click", focusStudyBay);
  root.querySelector("[data-close]").addEventListener("click",closeInspector);
  root.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (root.classList.contains("is-expanded")) {
      setExpanded(false);
      expand.focus({preventScroll:true});
    } else if (selected) closeInspector();
  });

  view = fit(null,-.43,initialPitch);
  goal = view.slice();
  if (!draw) {
    placeholder.hidden = false;
    return {updateBay, focusStudyBay, clearSelection};
  }

  canvas.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    placeholder.hidden = false;
    marker.hidden = true;
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    draw = null;
  });
  canvas.addEventListener("webglcontextrestored", () => {
    draw = createWebGL(canvas,geometry,scene);
    placeholder.hidden = !draw;
    invalidate();
  });
  root.querySelector("[data-camera-tools]").hidden = false;
  root.querySelector("[data-reset]").addEventListener("click", () => {
    framing = null;
    goal = fit(null,-.43,initialPitch);
    invalidate();
  });

  const modeButtons = [...root.querySelectorAll("[data-mode]")];
  for (const button of modeButtons) button.addEventListener("click", () => {
    mode = button.dataset.mode;
    modeButtons.forEach((item) => item.setAttribute("aria-pressed",String(item === button)));
  });
  function zoom(factor) {
    framing = undefined;
    goal[2] = clamp(goal[2]*factor,4,100);
    invalidate();
  }
  for (const button of root.querySelectorAll("[data-zoom]")) button.addEventListener("click", () => {
    zoom(button.dataset.zoom === "in" ? .82 : 1.22);
  });

  function pan(origin, dx, dy) {
    const basis = cameraBasis(origin,1);
    const units = 2*origin[2] / (focal*Math.max(canvas.clientHeight,1));
    const shift = add(scale(basis.right,-dx*units),scale(basis.up,dy*units));
    const target = add(origin.slice(3),shift).map((value) => clamp(value,-35,35));
    goal.splice(3,3,...target);
  }

  canvas.addEventListener("pointerdown", (event) => {
    if (!event.isPrimary || ![0,1,2].includes(event.button)) return;
    event.preventDefault();
    canvas.focus({preventScroll: true});
    delete canvas.dataset.hitComponent;
    drag = {id:event.pointerId,x:event.clientX,y:event.clientY,origin:goal.slice(),moved:false,
      pan: mode === "pan" || event.shiftKey || event.button !== 0, canPick: event.button === 0 && !event.shiftKey};
    canvas.setPointerCapture(event.pointerId);
  });
  function componentAt(event) {
    if (!camera) return null;
    const bounds = canvas.getBoundingClientRect();
    const point = [2*(event.clientX-bounds.left)/bounds.width-1,1-2*(event.clientY-bounds.top)/bounds.height];
    return hitTest(camera,point,geometry.structure);
  }

  canvas.addEventListener("pointerleave", () => { delete canvas.dataset.hitComponent; });
  canvas.addEventListener("pointermove", (event) => {
    if (drag?.id !== event.pointerId) {
      const component = event.pointerType === "mouse" && componentAt(event);
      if (component) canvas.dataset.hitComponent = component.id;
      else delete canvas.dataset.hitComponent;
      return;
    }
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx,dy) < 5) return;
    drag.moved = true;
    framing = undefined;
    canvas.classList.add("is-dragging");
    if (drag.pan) pan(drag.origin,dx,dy);
    else {
      goal[0] = drag.origin[0] - dx*.009;
      goal[1] = clamp(drag.origin[1] + dy*.009,.12,1.35);
    }
    invalidate();
  });
  function endDrag(event) {
    if (drag?.id !== event.pointerId) return;
    if (event.type === "pointerup" && drag.canPick && !drag.moved) {
      const hit = componentAt(event);
      if (hit) select(hit);
    }
    drag = null;
    canvas.classList.remove("is-dragging");
  }
  for (const event of ["pointerup","pointercancel","lostpointercapture"]) canvas.addEventListener(event,endDrag);
  canvas.addEventListener("contextmenu", (event) => event.preventDefault());
  canvas.addEventListener("wheel", (event) => {
    if (event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    zoom(event.deltaY > 0 ? 1.10 : .91);
  }, {passive:false});
  canvas.addEventListener("keydown", (event) => {
    const directions = {ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
    const direction = directions[event.key];
    if (direction) {
      event.preventDefault();
      framing = undefined;
      if (event.shiftKey || mode === "pan") pan(goal,direction[0]*24,direction[1]*24);
      else {
        goal[0] += direction[0]*.12;
        goal[1] = clamp(goal[1]+direction[1]*.08,.12,1.35);
      }
      invalidate();
    } else if (event.key === "+" || event.key === "-" || event.key === "=") {
      event.preventDefault();
      zoom(event.key === "-" ? 1.22 : .82);
    }
  });
  new ResizeObserver(() => {
    if (framing !== undefined) goal = fit(framing,goal[0],goal[1]);
    invalidate();
  }).observe(canvas);
  invalidate();
  return {updateBay, focusStudyBay, clearSelection};
}

export function bayReadings(rows) {
  const list = document.createElement("dl");
  list.className = "inspector-readings";
  for (const [label, reading, note] of rows) {
    const row = document.createElement("div");
    const name = document.createElement("dt");
    const value = document.createElement("dd");
    name.textContent = label;
    value.textContent = reading;
    row.append(name, value);
    if (note) {
      const details = document.createElement("dd");
      details.textContent = note;
      row.append(details);
    }
    list.append(row);
  }
  return list;
}

export function createBayView(canvas, useCanvas) {
  const scene = canvas.closest(".dolphin") ? dolphinScene : investigationScene;
  const geometry = bridgeGeometry(scene);
  const draw = useCanvas ? createCanvasFallback(canvas,geometry,scene) : createWebGL(canvas,geometry,scene);
  if (!draw) return null;
  function render(componentId) {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return null;
    const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
    const pixelWidth = Math.round(width * ratio);
    const pixelHeight = Math.round(height * ratio);
    if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
      canvas.width = pixelWidth;
      canvas.height = pixelHeight;
    }
    const aspect = width / height;
    const camera = cameraBasis([-.4,.31,Math.max(31,31/aspect),0,4,0],aspect);
    draw(camera,geometry.components.get(componentId));
    return true;
  }
  render.components = [...geometry.components.values()];
  return render;
}

const studioRoot = document.querySelector("[data-bridge]");
const studio = studioRoot ? mount(studioRoot) : null;
export const updateBay = (nodes, asset) => studio?.updateBay(nodes, asset);
export const focusStudyBay = () => studio?.focusStudyBay();
export const clearSelection = () => studio?.clearSelection();
