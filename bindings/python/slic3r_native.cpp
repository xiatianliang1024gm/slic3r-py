#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include "SimplePrint.hpp"
#include "Config.hpp"
#include "slic3r.hpp"

#include <boost/filesystem.hpp>
#include <algorithm>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

constexpr const char *CONFIG_CAPSULE_NAME = "slic3r.NativeConfig";
constexpr const char *MODEL_CAPSULE_NAME = "slic3r.NativeModel";

struct NativeConfigHandle {
    Slic3r::DynamicPrintConfig print_config;
    Slic3r::FullPrintConfig full_print_config;
};

struct NativeModelHandle {
    Slic3r::Model model;
};

std::string cli_key_from_python(const std::string &key)
{
    std::string normalized = key;
    for (char &ch : normalized) {
        if (ch == '_')
            ch = '-';
    }
    return normalized;
}

std::string py_to_utf8(PyObject *obj, const char *error_message)
{
    if (!PyUnicode_Check(obj))
        throw std::runtime_error(error_message);

    PyObject *utf8 = PyUnicode_AsUTF8String(obj);
    if (utf8 == nullptr)
        throw std::runtime_error(error_message);

    const char *value = PyBytes_AsString(utf8);
    if (value == nullptr) {
        Py_DECREF(utf8);
        throw std::runtime_error(error_message);
    }

    std::string out(value);
    Py_DECREF(utf8);
    return out;
}

std::vector<std::string> sequence_to_strings(PyObject *sequence, const char *error_message)
{
    PyObject *fast = PySequence_Fast(sequence, error_message);
    if (fast == nullptr)
        throw std::runtime_error(error_message);

    std::vector<std::string> out;
    const Py_ssize_t size = PySequence_Fast_GET_SIZE(fast);
    out.reserve(static_cast<size_t>(size));

    PyObject **items = PySequence_Fast_ITEMS(fast);
    for (Py_ssize_t i = 0; i < size; ++i)
        out.emplace_back(py_to_utf8(items[i], error_message));

    Py_DECREF(fast);
    return out;
}

std::vector<std::string> config_to_cli_args(
    PyObject *load_paths_obj,
    PyObject *cli_overrides_obj,
    PyObject *repeated_cli_overrides_obj)
{
    std::vector<std::string> args;

    for (const std::string &path : sequence_to_strings(load_paths_obj, "load_paths must be a sequence of strings")) {
        args.emplace_back("--load");
        args.emplace_back(path);
    }

    if (!PyDict_Check(cli_overrides_obj))
        throw std::runtime_error("cli_overrides must be a dict");
    if (!PyDict_Check(repeated_cli_overrides_obj))
        throw std::runtime_error("repeated_cli_overrides must be a dict");

    PyObject *key = nullptr;
    PyObject *value = nullptr;
    Py_ssize_t pos = 0;
    while (PyDict_Next(cli_overrides_obj, &pos, &key, &value)) {
        std::string opt_key = py_to_utf8(key, "cli_overrides keys must be strings");
        args.emplace_back("--" + cli_key_from_python(opt_key));
        args.emplace_back(py_to_utf8(value, "cli_overrides values must be strings"));
    }

    pos = 0;
    while (PyDict_Next(repeated_cli_overrides_obj, &pos, &key, &value)) {
        std::string opt_key = py_to_utf8(key, "repeated_cli_overrides keys must be strings");
        for (const std::string &item : sequence_to_strings(value, "repeated override values must be sequences of strings")) {
            args.emplace_back("--" + cli_key_from_python(opt_key));
            args.emplace_back(item);
        }
    }

    return args;
}

NativeConfigHandle build_config_handle(
    PyObject *load_paths_obj,
    PyObject *cli_overrides_obj,
    PyObject *repeated_cli_overrides_obj)
{
    NativeConfigHandle handle;

    for (const std::string &path : sequence_to_strings(load_paths_obj, "load_paths must be a sequence of strings")) {
        Slic3r::DynamicPrintConfig loaded;
        loaded.load(path);
        loaded.normalize();
        handle.print_config.apply(loaded);
    }

    if (!PyDict_Check(cli_overrides_obj))
        throw std::runtime_error("cli_overrides must be a dict");
    if (!PyDict_Check(repeated_cli_overrides_obj))
        throw std::runtime_error("repeated_cli_overrides must be a dict");

    PyObject *key = nullptr;
    PyObject *value = nullptr;
    Py_ssize_t pos = 0;
    while (PyDict_Next(cli_overrides_obj, &pos, &key, &value)) {
        const std::string opt_key = py_to_utf8(key, "cli_overrides keys must be strings");
        handle.print_config.set_deserialize_throw(opt_key, py_to_utf8(value, "cli_overrides values must be strings"));
    }

    pos = 0;
    while (PyDict_Next(repeated_cli_overrides_obj, &pos, &key, &value)) {
        const std::string opt_key = py_to_utf8(key, "repeated_cli_overrides keys must be strings");
        bool first = true;
        for (const std::string &item : sequence_to_strings(value, "repeated override values must be sequences of strings")) {
            handle.print_config.set_deserialize_throw(opt_key, item, !first);
            first = false;
        }
    }

    handle.print_config.normalize();
    handle.full_print_config.apply(handle.print_config, true);
    handle.full_print_config.validate();
    return handle;
}

NativeModelHandle *native_model_handle(PyObject *capsule)
{
    return static_cast<NativeModelHandle *>(PyCapsule_GetPointer(capsule, MODEL_CAPSULE_NAME));
}

NativeConfigHandle *native_config_handle(PyObject *capsule)
{
    return static_cast<NativeConfigHandle *>(PyCapsule_GetPointer(capsule, CONFIG_CAPSULE_NAME));
}

void destroy_native_model(PyObject *capsule)
{
    delete static_cast<NativeModelHandle *>(PyCapsule_GetPointer(capsule, MODEL_CAPSULE_NAME));
    PyErr_Clear();
}

void destroy_native_config(PyObject *capsule)
{
    delete static_cast<NativeConfigHandle *>(PyCapsule_GetPointer(capsule, CONFIG_CAPSULE_NAME));
    PyErr_Clear();
}

std::vector<NativeModelHandle *> sequence_to_model_handles(PyObject *sequence)
{
    PyObject *fast = PySequence_Fast(sequence, "models must be a sequence of model handles");
    if (fast == nullptr)
        throw std::runtime_error("models must be a sequence of model handles");

    std::vector<NativeModelHandle *> out;
    const Py_ssize_t size = PySequence_Fast_GET_SIZE(fast);
    out.reserve(static_cast<size_t>(size));

    PyObject **items = PySequence_Fast_ITEMS(fast);
    for (Py_ssize_t i = 0; i < size; ++i) {
        NativeModelHandle *handle = native_model_handle(items[i]);
        if (handle == nullptr) {
            Py_DECREF(fast);
            throw std::runtime_error("models must contain native model handles");
        }
        out.push_back(handle);
    }

    Py_DECREF(fast);
    return out;
}

Slic3r::IO::ExportFormat export_format_from_string(const std::string &value)
{
    if (value == "stl")
        return Slic3r::IO::STL;
    if (value == "obj")
        return Slic3r::IO::OBJ;
    if (value == "pov")
        return Slic3r::IO::POV;
    if (value == "amf")
        return Slic3r::IO::AMF;
    if (value == "3mf")
        return Slic3r::IO::TMF;
    throw std::runtime_error("unsupported export_format: " + value);
}

template <typename T>
T tuple_item_as(PyObject *sequence, Py_ssize_t index, const char *error_message)
{
    PyObject *item = PySequence_GetItem(sequence, index);
    if (item == nullptr)
        throw std::runtime_error(error_message);
    PyObject *number = PyNumber_Float(item);
    Py_DECREF(item);
    if (number == nullptr)
        throw std::runtime_error(error_message);
    const double value = PyFloat_AsDouble(number);
    Py_DECREF(number);
    if (PyErr_Occurred())
        throw std::runtime_error(error_message);
    return static_cast<T>(value);
}

Slic3r::Pointf pointf_from_sequence(PyObject *sequence, const char *error_message)
{
    if (!PySequence_Check(sequence) || PySequence_Size(sequence) != 2)
        throw std::runtime_error(error_message);
    return Slic3r::Pointf(tuple_item_as<double>(sequence, 0, error_message), tuple_item_as<double>(sequence, 1, error_message));
}

Slic3r::Pointf3 pointf3_from_sequence(PyObject *sequence, const char *error_message)
{
    if (!PySequence_Check(sequence) || PySequence_Size(sequence) != 3)
        throw std::runtime_error(error_message);
    return Slic3r::Pointf3(
        tuple_item_as<double>(sequence, 0, error_message),
        tuple_item_as<double>(sequence, 1, error_message),
        tuple_item_as<double>(sequence, 2, error_message));
}

bool dict_has_truthy(PyObject *dict, const char *key)
{
    PyObject *value = PyDict_GetItemString(dict, key);
    if (value == nullptr)
        return false;
    const int truth = PyObject_IsTrue(value);
    if (truth < 0)
        throw std::runtime_error(std::string("invalid boolean for ") + key);
    return truth != 0;
}

bool dict_has_key(PyObject *dict, const char *key)
{
    return PyDict_GetItemString(dict, key) != nullptr;
}

double dict_get_double(PyObject *dict, const char *key, const char *error_message)
{
    PyObject *value = PyDict_GetItemString(dict, key);
    if (value == nullptr)
        throw std::runtime_error(error_message);
    PyObject *number = PyNumber_Float(value);
    if (number == nullptr)
        throw std::runtime_error(error_message);
    const double out = PyFloat_AsDouble(number);
    Py_DECREF(number);
    if (PyErr_Occurred())
        throw std::runtime_error(error_message);
    return out;
}

PyObject *dict_get_value(PyObject *dict, const char *key, const char *error_message)
{
    PyObject *value = PyDict_GetItemString(dict, key);
    if (value == nullptr)
        throw std::runtime_error(error_message);
    return value;
}

std::string output_filepath_for_model(
    const Slic3r::Model &model,
    const std::string &output_dir,
    const std::string &extension,
    bool force_directory,
    bool multi_object_implies_directory)
{
    boost::filesystem::path input_file;
    for (auto object : model.objects) {
        if (!object->input_file.empty()) {
            input_file = object->input_file;
            break;
        }
    }

    std::string stem = input_file.empty() ? "model" : input_file.stem().string();
    boost::filesystem::path filename = stem + "." + extension;
    if (!output_dir.empty()) {
        boost::filesystem::path output_path(output_dir);
        if (force_directory || boost::filesystem::is_directory(output_path) || (multi_object_implies_directory && model.objects.size() > 1))
            return (output_path / filename).string();
        return output_path.string();
    }
    return (input_file.empty() ? filename : input_file.parent_path() / filename).string();
}

void apply_transform_payload(
    std::vector<Slic3r::Model> &models,
    const NativeConfigHandle &config_handle,
    PyObject *transform_payload)
{
    if (!PyDict_Check(transform_payload))
        throw std::runtime_error("transform_payload must be a dict");

    const bool needs_default_instances =
        dict_has_key(transform_payload, "center")
        || dict_has_key(transform_payload, "align_xy")
        || dict_has_key(transform_payload, "rotate")
        || dict_has_key(transform_payload, "rotate_x")
        || dict_has_key(transform_payload, "rotate_y")
        || dict_has_key(transform_payload, "scale")
        || dict_has_key(transform_payload, "scale_to_fit");
    if (needs_default_instances) {
        for (auto &model : models)
            model.add_default_instances();
    }

    if (dict_has_truthy(transform_payload, "merge")) {
        Slic3r::Model merged;
        for (const auto &model : models)
            merged.merge(model);

        if (!dict_has_truthy(transform_payload, "dont_arrange")) {
            merged.add_default_instances();
            const Slic3r::BoundingBoxf bb{ config_handle.full_print_config.bed_shape.values };
            merged.arrange_objects(config_handle.full_print_config.min_object_distance(), &bb);
        }
        models = {merged};
    }

    if (dict_has_key(transform_payload, "duplicate")) {
        const size_t copies = static_cast<size_t>(dict_get_double(transform_payload, "duplicate", "duplicate must be numeric"));
        const Slic3r::BoundingBoxf bb{ config_handle.full_print_config.bed_shape.values };
        for (auto &model : models) {
            const bool all_objects_have_instances = std::none_of(
                model.objects.begin(),
                model.objects.end(),
                [](Slic3r::ModelObject *object) { return object->instances.empty(); });
            if (all_objects_have_instances)
                model.duplicate(copies, config_handle.full_print_config.min_object_distance(), &bb);
            else {
                model.add_default_instances();
                model.duplicate_objects(copies, config_handle.full_print_config.min_object_distance(), &bb);
            }
        }
    }

    if (dict_has_key(transform_payload, "duplicate_grid")) {
        PyObject *value = dict_get_value(transform_payload, "duplicate_grid", "duplicate_grid is required");
        if (!PySequence_Check(value) || PySequence_Size(value) != 2)
            throw std::runtime_error("duplicate_grid must contain two values");
        const size_t x = static_cast<size_t>(tuple_item_as<double>(value, 0, "duplicate_grid must contain numbers"));
        const size_t y = static_cast<size_t>(tuple_item_as<double>(value, 1, "duplicate_grid must contain numbers"));
        const double distance = config_handle.full_print_config.duplicate_distance.value;
        for (auto &model : models)
            model.duplicate_objects_grid(x, y, (distance > 0) ? distance : 6);
    }

    if (dict_has_key(transform_payload, "center")) {
        const Slic3r::Pointf point = pointf_from_sequence(
            dict_get_value(transform_payload, "center", "center is required"),
            "center must contain two values");
        for (auto &model : models) {
            model.add_default_instances();
            model.center_instances_around_point(point);
            model.align_to_ground();
        }
    }

    if (dict_has_key(transform_payload, "align_xy")) {
        const Slic3r::Pointf point = pointf_from_sequence(
            dict_get_value(transform_payload, "align_xy", "align_xy is required"),
            "align_xy must contain two values");
        for (auto &model : models) {
            Slic3r::BoundingBoxf3 bb{ model.bounding_box() };
            model.translate(-(bb.min.x - point.x), -(bb.min.y - point.y), -bb.min.z);
        }
    }

    if (dict_has_key(transform_payload, "rotate")) {
        const double angle = dict_get_double(transform_payload, "rotate", "rotate must be numeric");
        for (auto &model : models)
            for (auto object : model.objects)
                object->rotate(Slic3r::Geometry::deg2rad(angle), Slic3r::Z);
    }
    if (dict_has_key(transform_payload, "rotate_x")) {
        const double angle = dict_get_double(transform_payload, "rotate_x", "rotate_x must be numeric");
        for (auto &model : models)
            for (auto object : model.objects)
                object->rotate(Slic3r::Geometry::deg2rad(angle), Slic3r::X);
    }
    if (dict_has_key(transform_payload, "rotate_y")) {
        const double angle = dict_get_double(transform_payload, "rotate_y", "rotate_y must be numeric");
        for (auto &model : models)
            for (auto object : model.objects)
                object->rotate(Slic3r::Geometry::deg2rad(angle), Slic3r::Y);
    }
    if (dict_has_key(transform_payload, "scale")) {
        const double factor = dict_get_double(transform_payload, "scale", "scale must be numeric");
        for (auto &model : models)
            for (auto object : model.objects)
                object->scale(factor);
    }
    if (dict_has_key(transform_payload, "scale_to_fit")) {
        const Slic3r::Pointf3 volume = pointf3_from_sequence(
            dict_get_value(transform_payload, "scale_to_fit", "scale_to_fit is required"),
            "scale_to_fit must contain three values");
        for (auto &model : models)
            for (auto object : model.objects)
                object->scale_to_fit(volume);
    }
    if (dict_has_truthy(transform_payload, "split")) {
        for (auto &model : models)
            model.split();
    }
    if (dict_has_truthy(transform_payload, "repair")) {
        for (auto &model : models)
            model.repair();
    }

    if (dict_has_key(transform_payload, "cut") || dict_has_key(transform_payload, "cut_x") || dict_has_key(transform_payload, "cut_y")) {
        std::vector<Slic3r::Model> new_models;
        for (auto &model : models) {
            model.repair();
            model.translate(0, 0, -model.bounding_box().min.z);

            Slic3r::Model out;
            for (auto object : model.objects) {
                if (dict_has_key(transform_payload, "cut_x"))
                    object->cut(Slic3r::X, dict_get_double(transform_payload, "cut_x", "cut_x must be numeric"), &out);
                else if (dict_has_key(transform_payload, "cut_y"))
                    object->cut(Slic3r::Y, dict_get_double(transform_payload, "cut_y", "cut_y must be numeric"), &out);
                else
                    object->cut(Slic3r::Z, dict_get_double(transform_payload, "cut", "cut must be numeric"), &out);
            }

            Slic3r::Model upper;
            Slic3r::Model lower;
            auto upper_obj = upper.add_object(*out.objects[0]);
            auto lower_obj = lower.add_object(*out.objects[1]);
            if (upper_obj->facets_count() > 0)
                new_models.push_back(upper);
            if (lower_obj->facets_count() > 0)
                new_models.push_back(lower);
        }
        models = new_models;
    } else if (dict_has_key(transform_payload, "cut_grid")) {
        std::vector<Slic3r::Model> new_models;
        const Slic3r::Pointf grid = pointf_from_sequence(
            dict_get_value(transform_payload, "cut_grid", "cut_grid is required"),
            "cut_grid must contain two values");
        for (auto &model : models) {
            Slic3r::TriangleMesh mesh = model.mesh();
            mesh.repair();

            Slic3r::TriangleMeshPtrs meshes = mesh.cut_by_grid(grid);
            size_t index = 0;
            for (Slic3r::TriangleMesh *tile : meshes) {
                Slic3r::Model out;
                auto object = out.add_object();
                object->add_volume(*tile);
                std::string base_name = "tile";
                for (auto source_object : model.objects) {
                    if (!source_object->input_file.empty()) {
                        base_name = boost::filesystem::path(source_object->input_file).stem().string();
                        break;
                    }
                }
                object->input_file = base_name + "_" + std::to_string(index++);
                delete tile;
                new_models.push_back(out);
            }
        }
        models = new_models;
    }
}

PyObject *return_exit_code(int result)
{
    return PyLong_FromLong(result);
}

PyObject *create_config(PyObject *, PyObject *args)
{
    PyObject *load_paths = nullptr;
    PyObject *cli_overrides = nullptr;
    PyObject *repeated_cli_overrides = nullptr;
    if (!PyArg_ParseTuple(args, "OOO", &load_paths, &cli_overrides, &repeated_cli_overrides))
        return nullptr;

    try {
        auto handle = std::make_unique<NativeConfigHandle>(
            build_config_handle(load_paths, cli_overrides, repeated_cli_overrides));
        return PyCapsule_New(handle.release(), CONFIG_CAPSULE_NAME, destroy_native_config);
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyObject *load_model(PyObject *, PyObject *args)
{
    PyObject *path = nullptr;
    if (!PyArg_ParseTuple(args, "O", &path))
        return nullptr;

    try {
        auto handle = std::make_unique<NativeModelHandle>();
        handle->model = Slic3r::Model::read_from_file(py_to_utf8(path, "path must be a string"));
        if (handle->model.objects.empty())
            throw std::runtime_error("model file is empty");
        return PyCapsule_New(handle.release(), MODEL_CAPSULE_NAME, destroy_native_model);
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyObject *run_cli(PyObject *, PyObject *args)
{
    PyObject *sequence = nullptr;
    if (!PyArg_ParseTuple(args, "O", &sequence))
        return nullptr;

    try {
        Slic3r::CLI cli;
        return return_exit_code(cli.run(sequence_to_strings(sequence, "run_cli() expects a sequence of strings")));
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_TypeError, e.what());
        return nullptr;
    }
}

PyObject *validate_config_handle(PyObject *, PyObject *args)
{
    PyObject *config = nullptr;
    if (!PyArg_ParseTuple(args, "O", &config))
        return nullptr;

    try {
        NativeConfigHandle *handle = native_config_handle(config);
        if (handle == nullptr)
            return nullptr;
        handle->full_print_config.validate();
        return return_exit_code(0);
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyObject *validate_config(PyObject *, PyObject *args)
{
    PyObject *load_paths = nullptr;
    PyObject *cli_overrides = nullptr;
    PyObject *repeated_cli_overrides = nullptr;
    if (!PyArg_ParseTuple(args, "OOO", &load_paths, &cli_overrides, &repeated_cli_overrides))
        return nullptr;

    try {
        std::vector<std::string> argv = config_to_cli_args(load_paths, cli_overrides, repeated_cli_overrides);
        argv.emplace_back("--help");
        Slic3r::CLI cli;
        return return_exit_code(cli.run(argv));
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_TypeError, e.what());
        return nullptr;
    }
}

PyObject *save_config_handle(PyObject *, PyObject *args)
{
    PyObject *config = nullptr;
    PyObject *output_path = nullptr;
    if (!PyArg_ParseTuple(args, "OO", &config, &output_path))
        return nullptr;

    try {
        NativeConfigHandle *handle = native_config_handle(config);
        if (handle == nullptr)
            return nullptr;
        handle->print_config.save(py_to_utf8(output_path, "output_path must be a string"));
        return return_exit_code(0);
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyObject *save_config(PyObject *, PyObject *args)
{
    PyObject *load_paths = nullptr;
    PyObject *cli_overrides = nullptr;
    PyObject *repeated_cli_overrides = nullptr;
    PyObject *output_path = nullptr;
    if (!PyArg_ParseTuple(args, "OOOO", &load_paths, &cli_overrides, &repeated_cli_overrides, &output_path))
        return nullptr;

    try {
        std::vector<std::string> argv = config_to_cli_args(load_paths, cli_overrides, repeated_cli_overrides);
        argv.emplace_back("--save");
        argv.emplace_back(py_to_utf8(output_path, "output_path must be a string"));
        Slic3r::CLI cli;
        return return_exit_code(cli.run(argv));
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_TypeError, e.what());
        return nullptr;
    }
}

PyObject *apply_transforms_handle(PyObject *, PyObject *args)
{
    PyObject *models = nullptr;
    PyObject *config = nullptr;
    PyObject *transform_payload = nullptr;
    PyObject *output_dir = nullptr;
    PyObject *export_format = nullptr;
    if (!PyArg_ParseTuple(args, "OOOOO", &models, &config, &transform_payload, &output_dir, &export_format))
        return nullptr;

    try {
        NativeConfigHandle *config_handle = native_config_handle(config);
        if (config_handle == nullptr)
            return nullptr;

        std::vector<Slic3r::Model> transformed_models;
        for (NativeModelHandle *handle : sequence_to_model_handles(models))
            transformed_models.push_back(handle->model);

        apply_transform_payload(transformed_models, *config_handle, transform_payload);

        const std::string output = py_to_utf8(output_dir, "output_dir must be a string");
        const Slic3r::IO::ExportFormat format = export_format_from_string(
            py_to_utf8(export_format, "export_format must be a string"));
        const std::string extension = Slic3r::IO::extensions.at(format);

        const bool force_directory = transformed_models.size() > 1;
        for (auto &model : transformed_models) {
            if (format == Slic3r::IO::STL || format == Slic3r::IO::OBJ || format == Slic3r::IO::POV)
                model.add_default_instances();
            const std::string outfile = output_filepath_for_model(model, output, extension, force_directory, true);
            Slic3r::IO::write_model.at(format)(model, outfile);
        }

        return return_exit_code(0);
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyObject *slice_to_gcode_handle(PyObject *, PyObject *args)
{
    PyObject *model = nullptr;
    PyObject *config = nullptr;
    PyObject *output_path = nullptr;
    if (!PyArg_ParseTuple(args, "OOO", &model, &config, &output_path))
        return nullptr;

    try {
        NativeModelHandle *model_handle = native_model_handle(model);
        NativeConfigHandle *config_handle = native_config_handle(config);
        if (model_handle == nullptr || config_handle == nullptr)
            return nullptr;

        Slic3r::SimplePrint print;
        print.apply_config(config_handle->print_config);
        print.arrange = true;
        print.center = true;
        print.set_model(model_handle->model);
        print.export_gcode(py_to_utf8(output_path, "output_path must be a string"));
        return return_exit_code(0);
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyObject *slice_to_gcode_handles(PyObject *, PyObject *args)
{
    PyObject *models = nullptr;
    PyObject *config = nullptr;
    PyObject *transform_payload = nullptr;
    PyObject *output_path = nullptr;
    if (!PyArg_ParseTuple(args, "OOOO", &models, &config, &transform_payload, &output_path))
        return nullptr;

    try {
        NativeConfigHandle *config_handle = native_config_handle(config);
        if (config_handle == nullptr)
            return nullptr;

        std::vector<Slic3r::Model> transformed_models;
        for (NativeModelHandle *handle : sequence_to_model_handles(models))
            transformed_models.push_back(handle->model);
        apply_transform_payload(transformed_models, *config_handle, transform_payload);

        const std::string output = py_to_utf8(output_path, "output_path must be a string");
        const bool force_directory = transformed_models.size() > 1;
        for (const auto &model : transformed_models) {
            Slic3r::SimplePrint print;
            print.apply_config(config_handle->print_config);
            print.arrange = !dict_has_truthy(transform_payload, "dont_arrange");
            print.center = !dict_has_key(transform_payload, "center")
                && !dict_has_key(transform_payload, "align_xy")
                && print.arrange;
            print.set_model(model);
            print.export_gcode(output_filepath_for_model(model, output, "gcode", force_directory, false));
        }

        return return_exit_code(0);
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyObject *slice_to_gcode(PyObject *, PyObject *args)
{
    PyObject *model_paths = nullptr;
    PyObject *load_paths = nullptr;
    PyObject *cli_overrides = nullptr;
    PyObject *repeated_cli_overrides = nullptr;
    PyObject *transform_args = nullptr;
    PyObject *output_path = nullptr;
    if (!PyArg_ParseTuple(
            args,
            "OOOOOO",
            &model_paths,
            &load_paths,
            &cli_overrides,
            &repeated_cli_overrides,
            &transform_args,
            &output_path))
        return nullptr;

    try {
        std::vector<std::string> argv = config_to_cli_args(load_paths, cli_overrides, repeated_cli_overrides);
        std::vector<std::string> transforms = sequence_to_strings(transform_args, "transform_args must be a sequence of strings");
        argv.insert(argv.end(), transforms.begin(), transforms.end());
        argv.emplace_back("--output");
        argv.emplace_back(py_to_utf8(output_path, "output_path must be a string"));
        argv.emplace_back("--export-gcode");
        std::vector<std::string> models = sequence_to_strings(model_paths, "model_paths must be a sequence of strings");
        argv.insert(argv.end(), models.begin(), models.end());
        Slic3r::CLI cli;
        return return_exit_code(cli.run(argv));
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_TypeError, e.what());
        return nullptr;
    }
}

PyObject *apply_transforms(PyObject *, PyObject *args)
{
    PyObject *model_paths = nullptr;
    PyObject *load_paths = nullptr;
    PyObject *cli_overrides = nullptr;
    PyObject *repeated_cli_overrides = nullptr;
    PyObject *transform_args = nullptr;
    PyObject *output_dir = nullptr;
    PyObject *export_format = nullptr;
    if (!PyArg_ParseTuple(
            args,
            "OOOOOOO",
            &model_paths,
            &load_paths,
            &cli_overrides,
            &repeated_cli_overrides,
            &transform_args,
            &output_dir,
            &export_format))
        return nullptr;

    try {
        std::vector<std::string> argv = config_to_cli_args(load_paths, cli_overrides, repeated_cli_overrides);
        std::vector<std::string> transforms = sequence_to_strings(transform_args, "transform_args must be a sequence of strings");
        argv.insert(argv.end(), transforms.begin(), transforms.end());
        const std::string output = py_to_utf8(output_dir, "output_dir must be a string");
        if (!output.empty()) {
            argv.emplace_back("--output");
            argv.emplace_back(output);
        }
        argv.emplace_back("--export-" + py_to_utf8(export_format, "export_format must be a string"));
        std::vector<std::string> models = sequence_to_strings(model_paths, "model_paths must be a sequence of strings");
        argv.insert(argv.end(), models.begin(), models.end());
        Slic3r::CLI cli;
        return return_exit_code(cli.run(argv));
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_TypeError, e.what());
        return nullptr;
    }
}

PyMethodDef methods[] = {
    {"create_config", create_config, METH_VARARGS, "Create a reusable native configuration handle."},
    {"load_model", load_model, METH_VARARGS, "Load a model and return a reusable native handle."},
    {"run_cli", run_cli, METH_VARARGS, "Run the Slic3r CLI in-process and return its exit code."},
    {"validate_config_handle", validate_config_handle, METH_VARARGS, "Validate a native config handle."},
    {"validate_config", validate_config, METH_VARARGS, "Validate Slic3r configuration and return its exit code."},
    {"save_config_handle", save_config_handle, METH_VARARGS, "Save a native config handle."},
    {"save_config", save_config, METH_VARARGS, "Save Slic3r configuration and return its exit code."},
    {"apply_transforms_handle", apply_transforms_handle, METH_VARARGS, "Apply transforms to loaded models and export them."},
    {"apply_transforms", apply_transforms, METH_VARARGS, "Apply transforms and export the requested format."},
    {"slice_to_gcode_handle", slice_to_gcode_handle, METH_VARARGS, "Slice a loaded model with a loaded config handle."},
    {"slice_to_gcode_handles", slice_to_gcode_handles, METH_VARARGS, "Slice loaded model handles with optional transforms."},
    {"slice_to_gcode", slice_to_gcode, METH_VARARGS, "Slice models to G-code and return the exit code."},
    {nullptr, nullptr, 0, nullptr},
};

PyModuleDef module = {
    PyModuleDef_HEAD_INIT,
    "_slic3r_native",
    "Native in-process Slic3r Python module.",
    -1,
    methods,
};

} // namespace

PyMODINIT_FUNC PyInit__slic3r_native(void)
{
    return PyModule_Create(&module);
}
